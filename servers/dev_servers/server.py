"""dev-servers: what is using which port, and start or stop your apps.

Tools: list_ports, start_server, server_errors, stop_server. Starting runs the
project's own code, so: only folders in ALLOWED_ROOTS and only fixed commands.
Stopping is limited to development programs from those folders.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil
from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from common import launcher, paths, roots, usage  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402

SERVER_NAME = "dev-servers"
DATA_DIR = paths.server_dir(SERVER_NAME)
STATE = DATA_DIR / "started.json"
ALLOWED_ROOTS = roots.load(BASE_DIR)
SCRIPTS = ("dev", "start", "serve", "preview")
DEV_PROGRAMS = {"node", "python", "pythonw", "java", "javaw", "bun", "deno", "dotnet", "cmd", "uvicorn"}
ERRORS = re.compile(r"(?i)error|exception|traceback|failed|EADDRINUSE|warn")

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stderr),
              logging.FileHandler(DATA_DIR / "server.log", encoding="utf-8")],
)
log = logging.getLogger(SERVER_NAME)

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)


def _started() -> dict[str, dict]:
    """The servers this tool started that are still running."""
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    alive = {}
    for folder, info in data.items():
        try:  # the start time guards against a reused process number
            if abs(psutil.Process(info["pid"]).create_time() - info["created"]) < 1:
                alive[folder] = info
        except psutil.Error:
            pass
    return alive


def _listening() -> dict[int, int]:
    """port -> process number."""
    found = {}
    for c in psutil.net_connections(kind="tcp"):
        if c.status == psutil.CONN_LISTEN and c.pid:
            found[c.laddr.port] = c.pid
    return found


def may_stop(name: str, command: list[str], cwd: str) -> bool:
    """True for a development program that runs from an allowed folder, but not this project."""
    if Path(name).stem.lower() not in DEV_PROGRAMS:
        return False
    places = [Path(p) for p in [cwd, *command[1:]] if p and Path(p).is_absolute()]
    if any(roots.inside(p, REPO_ROOT) for p in places):
        return False  # the dashboard and these MCP servers
    return any(roots.inside(p, root) for p in places for root in ALLOWED_ROOTS)


def _describe(pid: int) -> tuple[str, str, list[str]]:
    try:
        p = psutil.Process(pid)
        name = p.name()
    except psutil.Error:
        return "?", "", []
    try:
        return name, p.cwd(), p.cmdline()
    except psutil.Error:
        return name, "", []


def _end(pid: int) -> None:
    """Stop a process and everything it started."""
    try:
        parent = psutil.Process(pid)
        everything = [*parent.children(recursive=True), parent]
    except psutil.Error:
        return
    for p in everything:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(everything, timeout=5)


@mcp.tool()
@tool
def list_ports(port: int = 0) -> str:
    """Which programs are listening on which ports, and from which folder. `port` asks about one."""
    rows = []
    for number, pid in sorted(_listening().items()):
        if port and number != port:
            continue
        name, cwd, command = _describe(pid)
        if not port and Path(name).stem.lower() not in DEV_PROGRAMS:
            continue  # leave Windows services out of the overview
        rows.append(f"port {number}: {name} (process {pid}){' in ' + cwd if cwd else ''}")
    if not rows:
        return f"Nothing is listening on port {port}." if port else "No development programs are listening."
    return "\n".join(rows)


def _command(folder: Path, script: str) -> list[str]:
    package = folder / "package.json"
    if not package.is_file():
        raise ToolError("No package.json here. Only npm, pnpm and yarn projects can be started.")
    scripts = json.loads(package.read_text(encoding="utf-8-sig")).get("scripts", {})
    choices = [s for s in SCRIPTS if s in scripts]
    script = script or (choices[0] if choices else "")
    if script not in choices:
        raise ToolError(f"Choose a script this project has: {', '.join(choices) or 'none of ' + ', '.join(SCRIPTS)}.")
    manager = next((m for lock, m in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"))
                    if (folder / lock).is_file()), "npm")
    exe = shutil.which(manager)
    if not exe:
        raise ToolError(f"{manager} is not installed or not on PATH.")
    return [exe, "run", script]


@mcp.tool()
@tool
def start_server(path: str, script: str = "") -> str:
    """Start a project's dev server (package.json script dev, start, serve or preview) in the
    background and report its ports."""
    folder = roots.safe_folder(path, ALLOWED_ROOTS)
    state = _started()
    if str(folder) in state:
        return "It is already running. Use stop_server first to restart it."
    # Windows runs .cmd files through cmd.exe, which would act on these characters in a path
    if os.name == "nt" and set("&|<>^%") & set(str(folder)):
        raise ToolError("Rename the folder: its path has a character (& | < > ^ %) that is unsafe to run.")
    command = _command(folder, script)
    log_path = DATA_DIR / (re.sub(r"[^A-Za-z0-9]+", "_", str(folder))[-80:] + ".log")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(log_path, "wb") as out:
        process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=out,
                                   stderr=subprocess.STDOUT, creationflags=flags)
    ports: list[int] = []
    for _ in range(30):
        time.sleep(0.5)
        if process.poll() is not None:
            return f"It stopped straight away.\n{_tail(log_path)}"
        family = {process.pid, *(c.pid for c in psutil.Process(process.pid).children(recursive=True))}
        ports = sorted(n for n, pid in _listening().items() if pid in family)
        if ports:
            break
    state[str(folder)] = {"pid": process.pid, "created": psutil.Process(process.pid).create_time(),
                          "log": str(log_path)}
    STATE.write_text(json.dumps(state), encoding="utf-8")
    where = f"port {', '.join(map(str, ports))}" if ports else "no port yet"
    return f"Started `{' '.join(command[1:])}` ({where}). Use server_errors to check it."


def _tail(log_path: Path, limit: int = 30) -> str:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")[-200_000:]
    except OSError:
        return "No log."
    usage.add_source(len(text))
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", line)[:300] for line in text.splitlines() if line.strip()]
    hits = [line for line in lines if ERRORS.search(line)]
    return "\n".join(hits[-limit:]) if hits else "No errors. Last lines:\n" + "\n".join(lines[-8:])


@mcp.tool()
@tool
def server_errors(path: str) -> str:
    """Recent errors from a server that start_server started."""
    folder = str(roots.safe_folder(path, ALLOWED_ROOTS))
    info = _started().get(folder)
    log_path = DATA_DIR / (re.sub(r"[^A-Za-z0-9]+", "_", folder)[-80:] + ".log")
    return f"{'Running' if info else 'Not running'}.\n{_tail(log_path)}"


@mcp.tool()
@tool
def stop_server(path: str = "", port: int = 0) -> str:
    """Stop a server started here (give its folder), or the development program using a port."""
    if path:
        folder = str(roots.safe_folder(path, ALLOWED_ROOTS))
        state = _started()
        info = state.pop(folder, None)
        if not info:
            return "No server started here is running for that folder. Try stop_server with its port."
        _end(info["pid"])
        STATE.write_text(json.dumps(state), encoding="utf-8")
        return "Stopped."
    pid = _listening().get(port)
    if not pid:
        return f"Nothing is listening on port {port}."
    name, cwd, command = _describe(pid)
    if not may_stop(name, command, cwd):
        raise ToolError(f"Port {port} is used by {name}, which is not a development program from your "
                        "allowed folders. Stop it yourself if you are sure.")
    _end(pid)
    return f"Stopped {name} on port {port}."


if __name__ == "__main__":
    launcher.start_dashboard()
    mcp.run(transport="stdio")
