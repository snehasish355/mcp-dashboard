"""docker: container status and just the errors from their logs, instead of everything.

Tools: list_containers, container_errors, restart_container. Nothing here creates,
removes or runs a command inside a container.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from common import launcher, paths, usage  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402

SERVER_NAME = "docker"
DATA_DIR = paths.server_dir(SERVER_NAME)
ERRORS = re.compile(r"(?i)\b(error|exception|fatal|panic|traceback|failed|failure|refused|denied|warn(ing)?)\b"
                    r"|Exception:|Error:|^\s+at ")
# values of password=..., token: ... and the like are hidden before Claude sees a log
SECRET = re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key|authorization)\w*[\"']?\s*[:=]\s*(?:bearer\s+)?)"
                    r"[^\s\"',;]+|(://[^/\s:@]+:)[^/\s@]+(?=@)")

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stderr),
              logging.FileHandler(DATA_DIR / "server.log", encoding="utf-8")],
)
log = logging.getLogger(SERVER_NAME)

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)


def _docker(*args: str, timeout: int = 60) -> str:
    exe = shutil.which("docker")
    if not exe:
        raise ToolError("Docker is not installed, or `docker` is not on PATH.")
    try:
        result = subprocess.run([exe, *args], capture_output=True, stdin=subprocess.DEVNULL, encoding="utf-8",
                                errors="replace", timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ToolError("Docker did not answer in time.") from None
    if result.returncode:
        text = result.stderr.strip()
        if "docker API" in text or "docker daemon" in text:
            raise ToolError("Docker is not running. Start Docker Desktop and try again.")
        raise ToolError(f"Docker said: {text[:300]}")
    # `docker logs` sends the container's own stderr to stderr
    return result.stdout + (result.stderr if args[0] == "logs" else "")


def _name(container: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", container):
        raise ToolError("Give a container name or id from list_containers.")
    return container


def filter_errors(text: str, limit: int) -> str:
    lines = [SECRET.sub(lambda m: (m.group(1) or m.group(2)) + "***", line[:300]) for line in text.splitlines()]
    hits = [line for line in lines if ERRORS.search(line)]
    if hits:
        return f"{len(hits)} error or warning lines, newest last:\n" + "\n".join(hits[-limit:])
    return "No errors or warnings. Last lines:\n" + "\n".join(lines[-10:])


@mcp.tool()
@tool
def list_containers() -> str:
    """All containers with their state, image and ports."""
    out = _docker("ps", "-a", "--format", "{{.Names}}  [{{.Status}}]  {{.Image}}  {{.Ports}}")
    return out.strip() or "There are no containers."


@mcp.tool()
@tool
def container_errors(container: str, tail: int = 2000, max_lines: int = 40) -> str:
    """Only the error and warning lines from a container's recent log."""
    text = _docker("logs", "--tail", str(max(1, min(tail, 20000))), _name(container))
    if not text.strip():
        return "The log is empty."
    usage.add_source(len(text))
    return filter_errors(text, max(1, min(max_lines, 200)))


@mcp.tool()
@tool
def restart_container(container: str) -> str:
    """Restart one container."""
    _docker("restart", _name(container), timeout=120)
    return f"Restarted {container}."


if __name__ == "__main__":
    launcher.start_dashboard()
    mcp.run(transport="stdio")
