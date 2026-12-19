"""doc-reader: text from PDFs, Word files and images, read on this PC.

Tools: read_document (a short part of the text), ask_document (the local model
answers, so the text itself never reaches Claude).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import requests
from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from common import launcher, paths, roots, usage  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402

SERVER_NAME = "doc-reader"
DATA_DIR = paths.server_dir(SERVER_NAME)
ALLOWED_ROOTS = roots.load(BASE_DIR)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
CHAT_MODEL = os.environ.get("OLLAMA_CHAT_MODEL", "qwen2.5-coder:3b")
IMAGES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif"}
MAX_BYTES = 50_000_000
ASK_CHARS = 20_000
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stderr),
              logging.FileHandler(DATA_DIR / "server.log", encoding="utf-8")],
)
log = logging.getLogger(SERVER_NAME)

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)


def _pdf(path: Path) -> str:
    from pypdf import PdfReader  # slow to load, so only when needed
    pages = PdfReader(path).pages
    return "\n".join(f"--- page {i} ---\n{page.extract_text() or ''}" for i, page in enumerate(pages, 1))


def _docx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        if z.getinfo("word/document.xml").file_size > MAX_BYTES:
            raise ToolError("This document is too large.")
        tree = ElementTree.fromstring(z.read("word/document.xml"))
    return "\n".join("".join(t.text or "" for t in p.iter(f"{WORD}t")) for p in tree.iter(f"{WORD}p"))


def _image(path: Path) -> str:
    # Windows PowerShell 5.1: PowerShell 7 cannot load these Windows parts
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
         str(BASE_DIR / "ocr.ps1"), str(path)],
        capture_output=True, stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace", timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        log.error("OCR failed: %s", result.stderr[:500])
        raise ToolError("Windows could not read text from this image.")
    return result.stdout


def extract(path: str) -> str:
    file = roots.safe_file(path, ALLOWED_ROOTS)
    if file.stat().st_size > MAX_BYTES:
        raise ToolError("This file is over 50 MB.")
    kind = file.suffix.lower()
    reader = _pdf if kind == ".pdf" else _docx if kind == ".docx" else _image if kind in IMAGES else None
    if not reader:
        raise ToolError("Only PDF, Word (.docx) and image files can be read.")
    try:
        text = reader(file).strip()
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 - damaged or protected files fail in many ways
        log.warning("Could not read %s: %s", file.suffix, exc)
        raise ToolError("Could not read this file. It may be damaged or password protected.") from None
    if not any(line and not line.startswith("--- page ") for line in text.splitlines()):
        raise ToolError("No text found. A scanned PDF holds only pictures: save the page as an image.")
    return text


@mcp.tool()
@tool
def read_document(path: str, start: int = 0, max_chars: int = 4000) -> str:
    """Text from a PDF, .docx or image, a part at a time. `start` continues where you stopped."""
    text = extract(path)
    start = max(0, start)
    end = start + max(200, min(max_chars, 20_000))
    part = text[start:end]
    if start == 0:
        usage.add_source(len(text))
    more = f"\n\n[{len(text) - end} more characters. Continue with start={end}]" if end < len(text) else ""
    return part + more if part else "Nothing more to read."


@mcp.tool()
@tool
def ask_document(path: str, question: str) -> str:
    """Ask the local model about a PDF, .docx or image. The document stays on this PC."""
    text = extract(path)
    prompt = (f"Answer only from this document. If the answer is not in it, say so.\n\nQuestion: {question}"
              f"\n\nDocument:\n{text[:ASK_CHARS]}")
    try:
        reply = requests.post(f"{OLLAMA_URL}/api/generate", timeout=300,
                              json={"model": CHAT_MODEL, "prompt": prompt, "stream": False,
                                    "options": {"num_ctx": 8192, "temperature": 0.1}})
        reply.raise_for_status()
        data = reply.json()
    except (requests.RequestException, ValueError):
        raise ToolError("Ollama did not answer. Start it, or use read_document.") from None
    usage.add_tokens(CHAT_MODEL, data.get("prompt_eval_count"), data.get("eval_count"))
    usage.add_source(len(text))
    cut = "\n\n(Only the first part of this long document was read.)" if len(text) > ASK_CHARS else ""
    return data.get("response", "").strip() + cut


if __name__ == "__main__":
    launcher.start_dashboard()
    mcp.run(transport="stdio")
