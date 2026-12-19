"""Local MCP server that lets Claude use local Ollama models as tools.

Tools: ask_local, summarize_file, ask_file, summarize_folder, analyze_log,
commit_message, index_folder, search_index.

Rules this file follows:
  * Read-only: files are only ever opened for reading. Nothing is written except
    its own index and log in data/ollama-local/, and token counts in data/usage.db.
  * Only folders listed in ALLOWED_ROOTS may be read.
  * stdout is reserved for MCP protocol messages. All logging goes to stderr/file.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import requests
from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from common import launcher, paths, usage
from common.tools import ToolError, make_tool

# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
SERVER_NAME = "ollama-local"
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = paths.server_dir(SERVER_NAME)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
CHAT_MODEL = os.environ.get("OLLAMA_CHAT_MODEL", "qwen2.5-coder:3b")
EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")
DB_PATH = Path(os.environ.get("OLLAMA_MCP_DB") or DATA_DIR / "index.db")

NUM_CTX = 8192
KEEP_ALIVE = "2m"
CHAT_TIMEOUT = 300  # seconds; a 3B model on a 4 GB GPU can be slow on first load
EMBED_TIMEOUT = 120

CHUNK_SIZE = 900
CHUNK_OVERLAP = 100
EMBED_BATCH = 16
MAX_INDEX_FILE_BYTES = 1_000_000   # skip files bigger than ~1 MB when indexing
MAX_SUMMARY_CHARS = 12_000         # ~3-4k tokens, leaves room in an 8192 context
FOLDER_MAX_FILES = 30
FOLDER_TIME_BUDGET = 150          # seconds, so Claude does not give up waiting
FOLDER_HEAD_CHARS = 3_000
MAX_LOG_BYTES = 5_000_000
CODE_EXTENSIONS = [
    ".py", ".java", ".kt", ".js", ".jsx", ".ts", ".tsx", ".html", ".css",
    ".c", ".cpp", ".cs", ".go", ".rs", ".sql", ".sh", ".ps1", ".md",
]
SKIP_DIRS = {"node_modules", ".git", "build", ".gradle", "venv", ".venv", "__pycache__"}

class _OneLine(logging.Filter):
    """A newer client asks for methods this MCP library does not know. That is harmless, but the
    library logs dozens of lines for each, so keep only the first."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if message.startswith("Failed to validate"):
            record.msg, record.args = message.splitlines()[0], ()
        return True


# Log to a file and stderr only. NEVER print() - stdout is the MCP channel.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stderr),
        logging.FileHandler(DATA_DIR / "server.log", encoding="utf-8"),
    ],
)
for _handler in logging.getLogger().handlers:
    _handler.addFilter(_OneLine())
log = logging.getLogger("ollama-mcp")

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)  # pause, error messages and usage counting


# --------------------------------------------------------------------------- #
# ALLOWED_ROOTS and path safety
# --------------------------------------------------------------------------- #
def _load_allowed_roots() -> list[Path]:
    """ALLOWED_ROOTS env var (separated by ';') wins, else config.json."""
    raw: list[str] = []
    env = os.environ.get("ALLOWED_ROOTS", "").strip()
    if env:
        raw = [p for p in env.split(os.pathsep) if p.strip()]
    else:
        cfg = BASE_DIR / "config.json"
        if cfg.is_file():
            try:
                raw = list(json.loads(cfg.read_text(encoding="utf-8-sig")).get("allowed_roots", []))
            except (OSError, ValueError) as exc:
                log.error("Could not read config.json: %s", exc)
    roots = []
    for r in raw:
        try:
            roots.append(Path(r.strip().strip('"')).resolve())
        except (OSError, ValueError):
            log.error("Ignoring bad ALLOWED_ROOTS entry: %r", r)
    return roots


ALLOWED_ROOTS = _load_allowed_roots()
log.info("ALLOWED_ROOTS = %s", [str(r) for r in ALLOWED_ROOTS])


def _inside(child: Path, root: Path) -> bool:
    """True if child is root or lies under it (case-insensitive on Windows)."""
    try:
        c, r = os.path.normcase(str(child)), os.path.normcase(str(root))
        return os.path.commonpath([c, r]) == r
    except ValueError:  # different drives
        return False


def safe_path(user_path: str) -> Path:
    """Resolve user_path and make sure it is inside an allowed root.

    resolve() collapses '..' and follows symlinks/junctions first, so traversal
    tricks and links pointing outside are checked by their real destination.
    """
    if not ALLOWED_ROOTS:
        raise ToolError(
            "No folders are allowed yet. Set ALLOWED_ROOTS (env var) or create "
            "config.json next to server.py."
        )
    if not user_path or "\x00" in user_path:
        raise ToolError("Invalid path.")
    try:
        p = Path(user_path.strip().strip('"')).expanduser().resolve()
    except (OSError, ValueError, RuntimeError):
        raise ToolError("Invalid path.") from None
    if not any(_inside(p, root) for root in ALLOWED_ROOTS):
        raise ToolError(f"Access denied: '{user_path}' is outside the allowed folders.")
    return p


# --------------------------------------------------------------------------- #
# Ollama helpers
# --------------------------------------------------------------------------- #
def _post(endpoint: str, payload: dict, timeout: int) -> dict:
    try:
        resp = requests.post(f"{OLLAMA_URL}{endpoint}", json=payload, timeout=timeout)
    except requests.ConnectionError:
        raise ToolError("Ollama is not running. Start it first.") from None
    except requests.Timeout:
        raise ToolError("Ollama took too long to answer (timeout). Try a shorter input.") from None
    except requests.RequestException as exc:
        raise ToolError(f"Could not talk to Ollama: {exc.__class__.__name__}") from None

    if resp.status_code == 404:
        model = payload.get("model", "?")
        raise ToolError(f"Model '{model}' is not installed. Run: ollama pull {model}")
    if not resp.ok:
        detail = ""
        try:
            detail = resp.json().get("error", "")
        except ValueError:
            pass
        raise ToolError(f"Ollama error {resp.status_code}: {detail or resp.reason}")
    try:
        return resp.json()
    except ValueError:
        raise ToolError("Ollama returned an unreadable response.") from None


def generate(prompt: str, system: str = "") -> str:
    payload = {
        "model": CHAT_MODEL,
        "prompt": prompt,
        "stream": False,
        "keep_alive": KEEP_ALIVE,
        "options": {"num_ctx": NUM_CTX},
    }
    if system:
        payload["system"] = system
    data = _post("/api/generate", payload, CHAT_TIMEOUT)
    usage.add_tokens(CHAT_MODEL, data.get("prompt_eval_count"), data.get("eval_count"))
    return (data.get("response") or "").strip() or "(The model returned an empty reply.)"


def embed(texts: list[str]) -> np.ndarray:
    """Embed a list of texts -> float32 array (n, dim), L2-normalised."""
    data = _post(
        "/api/embed",
        {"model": EMBED_MODEL, "input": texts, "keep_alive": KEEP_ALIVE},
        EMBED_TIMEOUT,
    )
    usage.add_tokens(EMBED_MODEL, data.get("prompt_eval_count"), 0)
    vecs = np.asarray(data.get("embeddings") or [], dtype=np.float32)
    if vecs.ndim != 2 or len(vecs) != len(texts):
        raise ToolError("Ollama returned unexpected embedding data.")
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs / np.where(norms == 0, 1, norms)


# --------------------------------------------------------------------------- #
# File reading
# --------------------------------------------------------------------------- #
def read_text(path: Path, max_bytes: int | None = None) -> str | None:
    """Read a file as text. Returns None if it looks binary."""
    with open(path, "rb") as f:  # read-only
        raw = f.read(max_bytes) if max_bytes else f.read()
    if b"\x00" in raw[:8192]:
        return None
    return raw.decode("utf-8", errors="replace")


def chunk_text(text: str) -> list[str]:
    """Split into ~CHUNK_SIZE char chunks with CHUNK_OVERLAP overlap.

    Tries to cut at a newline near the end of each window so lines stay whole.
    """
    text = text.strip()
    if not text:
        return []
    chunks, start, n = [], 0, len(text)
    while start < n:
        end = min(start + CHUNK_SIZE, n)
        if end < n:
            nl = text.rfind("\n", start + CHUNK_SIZE // 2, end)
            if nl != -1:
                end = nl + 1
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


# --------------------------------------------------------------------------- #
# SQLite index
# --------------------------------------------------------------------------- #
def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS files(
            path TEXT PRIMARY KEY, mtime REAL, size INTEGER, sha256 TEXT);
        CREATE TABLE IF NOT EXISTS chunks(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
            chunk_no INTEGER NOT NULL, text TEXT NOT NULL, vector BLOB NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_chunks_path ON chunks(path);
        """
    )
    return con


def _walk(root: Path, exts: set[str]):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if Path(name).suffix.lower() in exts:
                yield Path(dirpath) / name


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
@mcp.tool()
@tool
def ask_local(prompt: str, system: str = "") -> str:
    """Ask the local Ollama model (qwen2.5-coder:3b) a question and return its reply.
    Good for quick, private, low-stakes code or text tasks."""
    if not prompt.strip():
        return "Prompt is empty."
    return generate(prompt, system)


@mcp.tool()
@tool
def summarize_file(path: str, max_words: int = 150) -> str:
    """Summarize a text or code file with the local model. Very long files are truncated."""
    p = safe_path(path)
    if not p.is_file():
        return f"Not a file: {path}"
    max_words = max(20, min(int(max_words), 1000))
    text = read_text(p, max_bytes=2_000_000)
    if text is None:
        return "This looks like a binary file; I can only summarize text or code."
    if not text.strip():
        return "The file is empty."

    note = ""
    if len(text) > MAX_SUMMARY_CHARS:
        half = MAX_SUMMARY_CHARS // 2
        text = text[:half] + "\n\n[... middle of file omitted ...]\n\n" + text[-half:]
        note = (
            f"\n\n(Note: the file is long, so only the first and last "
            f"{half} characters were summarized.)"
        )
    prompt = (
        f"Summarize the following file '{p.name}' in at most {max_words} words. "
        f"Say what it does and mention key functions or sections.\n\n"
        f"----- FILE START -----\n{text}\n----- FILE END -----"
    )
    answer = generate(prompt, "You are a concise technical summarizer.") + note
    usage.add_source(len(text) if not note else p.stat().st_size)
    return answer


def _relevant_parts(text: str, question: str) -> str:
    """For a long file, keep the start plus the chunks that share words with the question."""
    chunks = chunk_text(text)
    words = {w for w in re.findall(r"\w{3,}", question.lower())}
    scores = [sum(c.lower().count(w) for w in words) for c in chunks]
    ranked = [0] + sorted(range(1, len(chunks)), key=lambda i: -scores[i])
    picked, used = [], 0
    for i in ranked:
        if used + len(chunks[i]) > MAX_SUMMARY_CHARS:
            break
        picked.append(i)
        used += len(chunks[i])
    return "\n\n[...]\n\n".join(chunks[i] for i in sorted(picked))


@mcp.tool()
@tool
def ask_file(path: str, question: str) -> str:
    """Answer a question about one file using the local model, without loading the file
    into Claude's context. Use for 'what does X do' questions. Verify before editing code."""
    p = safe_path(path)
    if not p.is_file():
        return f"Not a file: {path}"
    if not question.strip():
        return "Question is empty."
    text = read_text(p, max_bytes=2_000_000)
    if text is None:
        return "This looks like a binary file; I can only read text or code."
    if not text.strip():
        return "The file is empty."

    size, note = len(text), ""
    if size > MAX_SUMMARY_CHARS:
        text = _relevant_parts(text, question)
        note = "\n\n(Note: the file is long, so only the parts matching the question were read.)"
    prompt = (
        f"File '{p.name}':\n----- FILE START -----\n{text}\n----- FILE END -----\n\n"
        f"Answer this question about the file, briefly: {question}"
    )
    answer = generate(prompt, "Answer only from the file. If it is not there, say so.") + note
    usage.add_source(size)
    return answer


@mcp.tool()
@tool
def summarize_folder(path: str, extensions: list[str] = CODE_EXTENSIONS) -> str:  # noqa: B006
    """One short line per file in a folder, written by the local model. Use to get to know
    a project without reading its files."""
    root = safe_path(path)
    if not root.is_dir():
        return f"Not a folder: {path}"
    exts = {("." + e.lstrip(".")).lower() for e in extensions if e.strip()}

    files = []
    for f in _walk(root, exts):
        try:
            real = f.resolve()
            if any(_inside(real, r) for r in ALLOWED_ROOTS) and real.stat().st_size:
                files.append(real)
        except OSError:
            continue
    if not files:
        return "No matching files in this folder."
    files.sort(key=lambda f: (len(f.parts), str(f).lower()))  # top-level files first

    lines, started = [], time.monotonic()
    for f in files[:FOLDER_MAX_FILES]:
        if time.monotonic() - started > FOLDER_TIME_BUDGET:
            break
        try:
            text = read_text(f, max_bytes=FOLDER_HEAD_CHARS)
            size = f.stat().st_size
        except OSError:
            continue
        if not text or not text.strip():
            continue
        answer = generate(
            f"File '{f.name}':\n{text}\n\nIn one sentence of at most 20 words, what is this file for?",
            "Reply with one plain sentence only.",
        )
        lines.append(f"{os.path.relpath(f, root)}: {' '.join(answer.split())[:200]}")
        usage.add_source(size)

    done = min(len(files), FOLDER_MAX_FILES)
    note = ""
    if len(lines) < len(files):
        note = (
            f"\n\n(Note: {len(lines)} of {len(files)} files summarized"
            f"{'; stopped early to save time' if len(lines) < done else ''}. "
            "Run it on a subfolder to see the rest.)"
        )
    return "\n".join(lines) + note


_ERROR_LINE = re.compile(r"error|exception|fail|fatal|traceback|caused by|panic|denied", re.I)


@mcp.tool()
@tool
def analyze_log(path: str, question: str = "") -> str:
    """Find the errors in a build, crash or server log with the local model, so the whole
    log does not have to be loaded into Claude's context."""
    p = safe_path(path)
    if not p.is_file():
        return f"Not a file: {path}"
    size = p.stat().st_size
    with open(p, "rb") as f:  # read-only; the end of a log matters most
        bom = f.read(2)  # only the start of the file says it is UTF-16
        start = max(0, size - MAX_LOG_BYTES)
        utf16 = bom in (b"\xff\xfe", b"\xfe\xff")  # PowerShell 5 writes UTF-16 logs
        f.seek(start - start % 2 if utf16 else start)
        raw = f.read()
    if utf16:
        encoding = "utf-16-le" if bom == b"\xff\xfe" else "utf-16-be"
        text = raw.decode(encoding, errors="replace").lstrip("\ufeff")
    elif b"\x00" in raw[:8192]:
        return "This looks like a binary file, not a log."
    else:
        text = raw.decode("utf-8", errors="replace")
    lines = [ln[:400] for ln in text.splitlines()]
    if not lines:
        return "The log is empty."

    hits = [i for i, ln in enumerate(lines) if _ERROR_LINE.search(ln)]
    wanted: set[int] = set()
    # the first errors are often the cause, the last ones the result
    for i in hits[:10] + hits[-20:]:
        wanted.update(range(max(0, i - 2), min(len(lines), i + 4)))
    picked = sorted(wanted) or range(max(0, len(lines) - 80), len(lines))
    excerpt = "\n".join(f"{i + 1}: {lines[i]}" for i in picked)
    if len(excerpt) > MAX_SUMMARY_CHARS:
        excerpt = excerpt[: MAX_SUMMARY_CHARS // 3] + "\n[...]\n" + excerpt[-2 * MAX_SUMMARY_CHARS // 3 :]

    answer = generate(
        f"Log excerpt with line numbers:\n{excerpt}\n\n"
        f"{question or 'What went wrong and what is the likely cause?'} Answer briefly.",
        "You analyse logs. Only report what the log shows.",
    )
    key = hits[:3] + [i for i in hits[-3:] if i not in hits[:3]]
    shown = "\n".join(f"{i + 1}: {lines[i][:200]}" for i in key)
    usage.add_source(size)
    found = f"{len(hits)} line(s) look like errors."
    if size > MAX_LOG_BYTES:
        found += " Only the end of this very large log was read; line numbers count from there."
    return f"{answer}\n\n{found}" + (f"\n{shown}" if shown else "")


def _git(folder: Path, *args: str) -> subprocess.CompletedProcess:
    """Run a read-only git command. stdin is closed so it cannot touch the MCP channel."""
    return subprocess.run(
        ["git", "-C", str(folder), "-c", "core.fsmonitor=false", *args],
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
        errors="replace", timeout=60,
    )


@mcp.tool()
@tool
def commit_message(repo_path: str) -> str:
    """Draft a git commit message from the local diff (staged changes, else unstaged),
    without sending the diff to Claude. Does not commit anything."""
    folder = safe_path(repo_path)
    if not folder.is_dir():
        return f"Not a folder: {repo_path}"
    if not shutil.which("git"):
        return "Git is not installed or not on PATH."
    if _git(folder, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return "This folder is not a git repository."

    # --relative keeps the diff inside this (allowed) folder
    base = ["diff", "--relative", "--no-ext-diff", "--no-textconv"]
    kind = "staged"
    diff = _git(folder, *base, "--cached").stdout
    if not diff.strip():
        kind, base_args = "unstaged", base
        diff = _git(folder, *base_args).stdout
    else:
        base_args = [*base, "--cached"]
    if not diff.strip():
        return "No changes to describe. (New files show up only after 'git add'.)"

    size, note = len(diff), ""
    if size > MAX_SUMMARY_CHARS:
        stat = _git(folder, *base_args, "--stat").stdout[:2000]
        diff = stat + "\n" + diff[: MAX_SUMMARY_CHARS - len(stat)]
        note = "\n\n(Note: the diff is long, so only the file list and the first part were read.)"
    answer = generate(
        f"Git diff:\n{diff}\n\nWrite a commit message: a summary line of at most 60 characters, "
        "a blank line, then up to 3 short bullet points.",
        "Reply with the commit message only.",
    )
    usage.add_source(size)
    return f"Draft from {kind} changes:\n\n{answer}{note}"


@mcp.tool()
@tool
def index_folder(
    path: str, extensions: list[str] = [".py", ".java", ".kt", ".md", ".txt"]  # noqa: B006
) -> str:
    """Index a folder for semantic search: split files into chunks, embed them with
    nomic-embed-text and store them in a local SQLite DB. Only changed files are re-indexed."""
    root = safe_path(path)
    if not root.is_dir():
        return f"Not a folder: {path}"
    exts = {("." + e.lstrip(".")).lower() for e in extensions if e.strip()}
    if not exts:
        return "No file extensions given."

    con = db()
    seen: set[str] = set()
    n_new = n_skipped = n_chunks = n_ignored = 0
    try:
        for f in _walk(root, exts):
            try:
                real = f.resolve()
                if not any(_inside(real, r) for r in ALLOWED_ROOTS):
                    n_ignored += 1  # symlink pointing outside the allowed roots
                    continue
                st = real.stat()
            except OSError:
                n_ignored += 1
                continue
            if st.st_size > MAX_INDEX_FILE_BYTES:
                n_ignored += 1
                continue
            key = str(real)
            seen.add(key)

            row = con.execute("SELECT mtime, size, sha256 FROM files WHERE path=?", (key,)).fetchone()
            if row and row[0] == st.st_mtime and row[1] == st.st_size:
                n_skipped += 1
                continue
            raw = read_text(real)
            if raw is None:
                n_ignored += 1
                continue
            digest = hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()
            if row and row[2] == digest:  # touched but content identical
                con.execute("UPDATE files SET mtime=?, size=? WHERE path=?", (st.st_mtime, st.st_size, key))
                con.commit()
                n_skipped += 1
                continue

            chunks = chunk_text(raw)
            vectors = []
            for i in range(0, len(chunks), EMBED_BATCH):
                batch = ["search_document: " + c for c in chunks[i : i + EMBED_BATCH]]
                vectors.append(embed(batch))
            vecs = np.vstack(vectors) if vectors else np.empty((0, 0), np.float32)

            # one transaction per file: replace old chunks atomically
            con.execute("DELETE FROM files WHERE path=?", (key,))
            con.execute("INSERT INTO files VALUES (?,?,?,?)", (key, st.st_mtime, st.st_size, digest))
            con.executemany(
                "INSERT INTO chunks(path, chunk_no, text, vector) VALUES (?,?,?,?)",
                [(key, n, c, vecs[n].tobytes()) for n, c in enumerate(chunks)],
            )
            con.commit()
            n_new += 1
            n_chunks += len(chunks)
            log.info("indexed %s (%d chunks)", key, len(chunks))

        # drop files under this folder that no longer exist on disk
        n_removed = 0
        for (p,) in con.execute("SELECT path FROM files").fetchall():
            # files of other types stay: this run did not look for them
            gone = not Path(p).is_file() or Path(p).suffix.lower() in exts
            if p not in seen and gone and _inside(Path(p), root):
                con.execute("DELETE FROM files WHERE path=?", (p,))
                n_removed += 1
        con.commit()
    finally:
        con.close()

    return (
        f"Indexed {n_new} file(s) ({n_chunks} chunks). "
        f"Unchanged and skipped: {n_skipped}. Removed (deleted on disk): {n_removed}. "
        f"Ignored (too big, binary or unreadable): {n_ignored}."
    )


@mcp.tool()
@tool
def search_index(query: str, top_k: int = 5, full: bool = False) -> str:
    """Semantic search over folders indexed with index_folder. Returns file path, score and
    a short snippet for each match. Set full=True only if you need the whole text blocks."""
    if not query.strip():
        return "Query is empty."
    top_k = max(1, min(int(top_k), 20))
    if not DB_PATH.exists():
        return "The index is empty. Run index_folder first."

    con = db()
    try:
        rows = con.execute("SELECT path, chunk_no, text, vector FROM chunks").fetchall()
    finally:
        con.close()
    # only search files that are still inside the allowed roots
    rows = [r for r in rows if any(_inside(Path(r[0]), root) for root in ALLOWED_ROOTS)]
    if not rows:
        return "The index is empty. Run index_folder first."

    q = embed(["search_query: " + query])[0]
    mat = np.vstack([np.frombuffer(r[3], dtype=np.float32) for r in rows])
    if mat.shape[1] != q.shape[0]:
        return "Index was built with a different embedding model. Re-index your folder."
    norms = np.linalg.norm(mat, axis=1)
    scores = (mat @ q) / np.where(norms == 0, 1, norms)  # cosine similarity
    order = np.argsort(-scores)[:top_k]

    out = []
    for rank, i in enumerate(order, 1):
        path, chunk_no, text, _ = rows[i]
        if not full:
            text = "  " + " | ".join(ln.strip() for ln in text.splitlines() if ln.strip())[:160]
        out.append(f"#{rank}  score={scores[i]:.3f}  {path}  (chunk {chunk_no})\n{text}")
    return ("\n\n---\n\n" if full else "\n").join(out)


if __name__ == "__main__":
    launcher.start_dashboard()
    mcp.run(transport="stdio")
