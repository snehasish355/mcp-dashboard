"""Start the dashboard in the background when an MCP server starts.

Claude Desktop and Claude Code (VS Code, IntelliJ) start the servers, so calling
start_dashboard() at server start-up brings the dashboard up with Claude. It opens
the browser only if the dashboard was not already running. Set
MCP_DASHBOARD_AUTOSTART=0 to turn this off.
"""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
from pathlib import Path

from .paths import REPO_ROOT

log = logging.getLogger("mcp-dashboard.launcher")


def dashboard_port() -> int:
    return int(os.environ.get("DASHBOARD_PORT", "8765"))


def start_dashboard() -> None:
    if os.environ.get("MCP_DASHBOARD_AUTOSTART", "1") == "0":
        return
    try:
        with socket.create_connection(("127.0.0.1", dashboard_port()), timeout=0.5):
            return  # already running
    except OSError:
        pass
    python = Path(sys.executable).with_name("pythonw.exe")  # no console window
    command = [str(python if python.exists() else sys.executable), "-m", "dashboard", "--open"]
    # its own process group, and outside the client's job, so it keeps running after the session ends
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for extra in (getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0), 0):
        try:
            # never share stdin/stdout: for a server they carry the MCP messages
            subprocess.Popen(command, cwd=REPO_ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=flags | extra)
            return
        except OSError as exc:  # some clients do not allow leaving their job
            log.info("Dashboard start: %s", exc)
