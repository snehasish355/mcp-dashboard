"""test-runner: runs a project's tests on this PC and gives Claude only the failures.

Tools: find_test_projects, run_tests.

Running tests runs the project's own code, so: only folders in ALLOWED_ROOTS, only the
fixed commands in runners.py (never a command from Claude), and a time limit.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
for _path in (str(REPO_ROOT), str(BASE_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import runners  # noqa: E402
from common import launcher, paths, roots, usage  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402

SERVER_NAME = "test-runner"
DATA_DIR = paths.server_dir(SERVER_NAME)
ALLOWED_ROOTS = roots.load(BASE_DIR)
MAX_LOG_BYTES = 5_000_000

# Log to a file and stderr only. Never print(): stdout carries the MCP messages.
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stderr),
              logging.FileHandler(DATA_DIR / "server.log", encoding="utf-8")],
)
log = logging.getLogger(SERVER_NAME)

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)


def _stop(process: subprocess.Popen) -> None:
    """Stop the tests and everything they started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True,
                       stdin=subprocess.DEVNULL)
    else:
        process.kill()


@mcp.tool()
@tool
def find_test_projects(path: str) -> str:
    """List the projects with tests at or below a folder, and their kind
    (maven, gradle, node or python)."""
    root = roots.safe_folder(path, ALLOWED_ROOTS)
    found = runners.find_projects(root)
    if not found:
        return "No Maven, Gradle, Node or Python tests found here."
    lines = [f"{folder}  [{', '.join(kinds)}]" for folder, kinds in found[:40]]
    return "\n".join(lines)


@mcp.tool()
@tool
def run_tests(path: str, only: str = "", kind: str = "", timeout_seconds: int = 300) -> str:
    """Run a project's tests (Java, Kotlin, Android, Python, JavaScript/TypeScript) and
    return only the failures and totals. `only` narrows the run: a test class or name.
    `kind` picks maven, gradle, node or python when a folder has several."""
    folder = roots.safe_folder(path, ALLOWED_ROOTS)
    if only and not re.fullmatch(r"[A-Za-z0-9_.*#$\[\]/: ,][A-Za-z0-9_.*#$\[\]/: ,-]{0,200}", only):
        raise ToolError("`only` may hold a test class or name: letters, digits and . _ * # : / [ ] , -")
    found = runners.kinds(folder)
    if not found:
        raise ToolError("No tests found in this folder. Use find_test_projects to see where they are.")
    if kind and kind not in found:
        raise ToolError(f"This folder has no {kind} tests. It has: {', '.join(found)}.")
    kind = kind or found[0]
    # Windows runs .cmd files through cmd.exe, which would act on these characters in a path
    if os.name == "nt" and set("&|<>^%") & set(str(folder)):
        raise ToolError("Rename the folder: its path has a character (& | < > ^ %) that is unsafe to run.")
    try:
        command = runners.command(folder, kind, only)
    except runners.Missing as exc:
        raise ToolError(str(exc)) from None

    env = dict(os.environ, CI="true")  # CI stops jest and vitest from watching for changes
    env.pop("PYTHONPATH", None)
    if kind in ("maven", "gradle") and (home := runners.java_home()):
        env["JAVA_HOME"] = home
    limit = max(10, min(int(timeout_seconds), 1800))
    log_path = DATA_DIR / "last-run.log"
    started = time.monotonic()
    with open(log_path, "wb") as out:  # a file, so a chatty build cannot block on a full pipe
        process = subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                   stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            code = process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            _stop(process)
            process.wait(timeout=30)
            code = None
    with open(log_path, "rb") as f:
        f.seek(max(0, log_path.stat().st_size - MAX_LOG_BYTES))
        output = f.read().decode("utf-8", errors="replace")
    seconds = time.monotonic() - started
    status = ("PASSED" if code == 0 else f"STOPPED after {limit} seconds" if code is None
              else f"FAILED (exit code {code})")
    usage.add_source(len(output))  # Claude would otherwise have read the whole output
    return (f"{status}: {kind} tests in {seconds:.0f}s\n\n{runners.summarize(kind, output, code == 0)}"
            f"\n\nFull output: {log_path}")


if __name__ == "__main__":
    launcher.start_dashboard()
    mcp.run(transport="stdio")
