"""git-guard: checks that a push would not publish your identity or a secret.

Tools: check_repo, install_push_hook. The checks are in checks.py, which the
pre-push hook (hook.py) also uses, so your own pushes are checked too.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import requests
from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
for _path in (str(REPO_ROOT), str(BASE_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import checks  # noqa: E402
from common import launcher, paths, roots, usage  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402

SERVER_NAME = "git-guard"
DATA_DIR = paths.server_dir(SERVER_NAME)
ALLOWED_ROOTS = roots.load(BASE_DIR)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
CHAT_MODEL = os.environ.get("OLLAMA_CHAT_MODEL", "qwen2.5-coder:3b")
REVIEW_CHARS = 12_000

# Log to a file and stderr only. Never print(): stdout carries the MCP messages.
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stderr),
              logging.FileHandler(DATA_DIR / "server.log", encoding="utf-8")],
)
log = logging.getLogger(SERVER_NAME)

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)


def _review(repo: Path) -> str:
    """The local model's opinion of the unpushed diff. Advice only."""
    diff = checks.git(repo, "log", "-p", "--no-color", "--no-ext-diff", "--no-textconv",
                      "--format=commit %h %s", "HEAD", "--not", "--remotes")
    diff += checks.git(repo, "diff", "HEAD", "--no-color", "--no-ext-diff", "--no-textconv")
    if not diff.strip():
        return ""
    prompt = ("Review this git diff before it is published. List at most 5 real problems: bugs, debug "
              "leftovers, personal information. If there are none, say 'No problems seen.'\n\n"
              + diff[:REVIEW_CHARS])
    try:
        reply = requests.post(f"{OLLAMA_URL}/api/generate", timeout=300,
                              json={"model": CHAT_MODEL, "prompt": prompt, "stream": False,
                                    "options": {"num_ctx": 8192, "temperature": 0.1}})
        reply.raise_for_status()
        data = reply.json()
    except (requests.RequestException, ValueError):
        return "\n\nLocal review skipped: Ollama did not answer."
    usage.add_tokens(CHAT_MODEL, data.get("prompt_eval_count"), data.get("eval_count"))
    usage.add_source(len(diff))
    cut = " (first part of a long diff)" if len(diff) > REVIEW_CHARS else ""
    return f"\n\nLocal model review{cut}, may be wrong:\n{data.get('response', '').strip()}"


@mcp.tool()
@tool
def check_repo(path: str, whole_history: bool = False, review: bool = False) -> str:
    """Before committing or pushing: look for emails, personal names, secrets and large files
    in uncommitted changes and unpushed commits. `whole_history` also checks what is already
    pushed. `review` adds the local model's comments on the diff."""
    repo = roots.safe_folder(path, ALLOWED_ROOTS)
    try:
        guard = checks.Guard()
        found = guard.pending(repo)
        has_commits = checks.git(repo, "rev-list", "--all", "-n", "1").strip()
        if has_commits:
            found += guard.commits(repo, ["--all"] if whole_history else ["HEAD", "--not", "--remotes"])
        extra = _review(repo) if review and has_commits else ""
    except (checks.GitError, ValueError) as exc:
        raise ToolError(f"Could not check, so do not treat it as safe: {exc}") from None
    scope = "all history" if whole_history else "unpushed commits"
    if not found:
        return f"CLEAN: nothing private found in uncommitted changes and {scope}.{extra}"
    return f"PROBLEMS in uncommitted changes or {scope}. Do not push:\n{checks.report(found)}{extra}"


@mcp.tool()
@tool
def install_push_hook(path: str) -> str:
    """Make Git itself run these checks on every push of this repository."""
    repo = roots.safe_folder(path, ALLOWED_ROOTS)
    try:
        hook = checks.install_hook(repo, sys.executable)
    except checks.GitError as exc:
        raise ToolError(str(exc)) from None
    return f"Installed {hook}. Every push of this repository is now checked."


if __name__ == "__main__":
    launcher.start_dashboard()
    mcp.run(transport="stdio")
