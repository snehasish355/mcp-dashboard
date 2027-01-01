"""Find the local MCP servers on this PC, show their status, and start/stop them.

Used by the dashboard. Only names, types and commands are read from the config
files; environment variables (which may hold secrets) are never shown. For an open
connection, the folder and chat name come from Claude Code's session file.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from common import pause
from common.paths import REPO_ROOT

from . import notion_pages

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def configured_servers() -> dict[str, dict]:
    """name -> {command, args, url, where} from Claude Code and Claude Desktop."""
    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA", home))
    roaming = Path(os.environ.get("APPDATA", home))
    sources = []  # (label, mcpServers dict)

    code = _load(home / ".claude.json")
    sources.append(("Claude Code", code.get("mcpServers")))
    for folder, project in (code.get("projects") or {}).items():
        label = f"Claude Code ({Path(folder).name})"
        sources.append((label, (project or {}).get("mcpServers")))
        sources.append((label, _load(Path(folder) / ".mcp.json").get("mcpServers")))
    desktop = [roaming / "Claude" / "claude_desktop_config.json",
               *local.glob("Claude-Data/*/claude_desktop_config.json"),
               *local.glob("Packages/*Claude*/LocalCache/Roaming/Claude/claude_desktop_config.json")]
    for path in desktop:
        sources.append(("Claude Desktop", _load(path).get("mcpServers")))

    servers: dict[str, dict] = {}
    for label, entries in sources:
        for name, cfg in (entries or {}).items():
            if not isinstance(cfg, dict):
                continue
            server = servers.setdefault(name, {
                "command": str(cfg.get("command") or ""),
                "args": [str(a) for a in cfg.get("args") or []],
                "url": str(cfg.get("url") or ""),
                "where": [],
            })
            if label not in server["where"]:
                server["where"].append(label)
    return servers


def _processes() -> list[dict]:
    query = ("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine,"
             "ExecutablePath,@{n='Started';e={$_.CreationDate.ToString('s')}} | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", query],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20, creationflags=NO_WINDOW,
        ).stdout
        return json.loads(out)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def is_ours(server: dict) -> bool:
    """True for a server that lives in this project, so it understands Pause."""
    for arg in server["args"]:
        path = Path(arg)
        # only full paths count: a bare name like "some-package" would resolve inside this folder
        if not path.is_absolute():
            continue
        try:
            if path.resolve().is_relative_to(REPO_ROOT):
                return True
        except OSError:
            continue
    return False


def _norm(text: str) -> str:
    return text.replace("\\", "/").lower()


def _matches(server: dict, processes: list[dict], all_parts: bool = False) -> list[dict]:
    """The top process of each running copy of a stdio server (or every process of it)."""
    command = Path(server["command"]).stem.lower()
    needles = [_norm(a) for a in server["args"]] or [_norm(server["command"])]
    if not command or not any(len(n) > 3 for n in needles):
        return []  # too vague to identify safely
    found = {}
    for p in processes:
        line = _norm(p.get("CommandLine") or "")
        # npx and friends run as node or cmd, so look for the command anywhere in the line
        if command in line and all(n in line for n in needles):
            found[p["ProcessId"]] = p
    if all_parts:
        return list(found.values())
    return [p for p in found.values() if p.get("ParentProcessId") not in found]


# program name of an editor or terminal that can sit above a connection -> what to call it
HOSTS = {"code.exe": "VS Code", "idea64.exe": "IntelliJ IDEA", "pycharm64.exe": "PyCharm",
         "studio64.exe": "Android Studio", "cursor.exe": "Cursor", "windowsterminal.exe": "Terminal"}


def _app(parent: dict, by_id: dict) -> str:
    """Which app opened a connection, judged from the parent process and those above it."""
    path = _norm(parent.get("ExecutablePath") or "")
    name = (parent.get("Name") or "").lower()
    if name == "claude.exe" and ("/windowsapps/" in path or "/anthropicclaude/" in path):
        return "Claude Desktop"
    seen, current = set(), parent
    while current and current["ProcessId"] not in seen:
        seen.add(current["ProcessId"])
        host = HOSTS.get((current.get("Name") or "").lower())
        if host:
            return f"Claude Code in {host}" if name in ("claude.exe", "node.exe") else host
        current = by_id.get(current.get("ParentProcessId"))
    return "Claude Code" if name == "claude.exe" else parent.get("Name") or "Unknown app"


def _since(started: str) -> str:
    try:
        when = datetime.fromisoformat(started)
    except (TypeError, ValueError):
        return ""
    return f"{when:%H:%M}" if when.date() == datetime.now().date() else f"{when:%d %b %H:%M}"


def connections(running: list[dict], processes: list[dict]) -> list[dict]:
    """Who is connected to a program server, and from where. One entry per running copy."""
    by_id = {p["ProcessId"]: p for p in processes}
    found = []
    for p in sorted(running, key=lambda p: p.get("Started") or ""):
        parent = by_id.get(p.get("ParentProcessId"))
        session = _load(Path.home() / ".claude" / "sessions" / f"{p.get('ParentProcessId')}.json")
        found.append({
            "app": _app(parent, by_id) if parent else "App has closed",
            "folder": str(session.get("cwd") or ""),
            "chat": str(session.get("name") or ""),
            "since": _since(p.get("Started")),
            "pid": p["ProcessId"],
        })
    return found


def _port_open(url: str, wait: float = 1) -> bool | None:
    """True/False for a server on this PC, None for a remote address."""
    parts = urlparse(url)
    if parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        return None
    try:
        with socket.create_connection((parts.hostname, parts.port or 80), timeout=wait):
            return True
    except OSError:
        return False


def server_status() -> list[dict]:
    processes = _processes()
    rows = []
    for name, server in sorted(configured_servers().items()):
        row = {"name": name, "where": ", ".join(server["where"]), "copies": 0, "connections": [],
               "ours": is_ours(server),
               "kind": "web address" if server["url"] else "program"}
        if server["url"]:
            up = _port_open(server["url"])
            row["state"] = "remote" if up is None else "running" if up else "stopped"
        else:
            running = _matches(server, processes)
            row["copies"] = len(running)
            row["connections"] = connections(running, processes)
            row["state"] = "running" if running else "waiting"
        if row["ours"] and pause.is_paused(name):
            row["state"] = "paused"
        rows.append(row)
    return rows


def ollama_status() -> dict:
    off = {"running": False, "version": "", "loaded": []}
    # Windows takes seconds to refuse a connection, so do not wait for it on every page view
    if _port_open(OLLAMA_URL, wait=0.3) is False:
        return off
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/version", timeout=2) as r:
            version = json.load(r).get("version", "?")
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/ps", timeout=2) as r:
            loaded = [m.get("name", "?") for m in json.load(r).get("models", [])]
    except (OSError, ValueError):
        return off
    return {"running": True, "version": version, "loaded": loaded}


# --------------------------------------------------------------------------- #
# Actions. Each returns a short message for the page.
# --------------------------------------------------------------------------- #
def _kill(*args: str) -> bool:
    return subprocess.run(["taskkill", "/F", *args], capture_output=True, creationflags=NO_WINDOW,
                          timeout=20).returncode == 0


def act(action: str, name: str = "") -> str:
    if action == "ollama-start":
        if ollama_status()["running"]:
            return "Ollama is already running."
        exe = shutil.which("ollama") or str(
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe")
        try:
            subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             creationflags=NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        except OSError:
            return "Could not find Ollama."
        return "Ollama is starting. Refresh in a few seconds."
    if action == "ollama-stop":
        # the tray app first, or it would start the engine again
        stopped = [_kill("/IM", image) for image in ("ollama app.exe", "ollama.exe")]
        _kill("/IM", "llama-server.exe")
        return "Ollama stopped." if any(stopped) else "Ollama was not running."
    if action in ("notion-lock-all", "notion-unlock-all"):
        return notion_pages.start(action == "notion-lock-all")
    if action in ("pause", "resume"):
        server = configured_servers().get(name)
        if not server or not is_ours(server):
            return "Only the servers in this project can be paused."
        pause.set_paused(name, action == "pause")
        return f"{name} {'paused' if action == 'pause' else 'resumed'}."
    if action == "stop":
        server = configured_servers().get(name)
        if not server or server["url"]:
            return "That server cannot be stopped from here."
        processes = _processes()
        running = _matches(server, processes)
        if not running:
            return "It was not running."
        # not the whole process tree: that would also close a dashboard the server launched
        for p in _matches(server, processes, all_parts=True):
            _kill("/PID", str(p["ProcessId"]))
        return f"Stopped {len(running)} running copy(ies). Claude starts it again in a new session."
    return "Unknown action."
