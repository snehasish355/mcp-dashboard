"""Where runtime files go.

Everything a server or the dashboard writes (logs, databases, pause flags) goes
under one data folder, which .gitignore keeps out of Git. Set MCP_DASHBOARD_DATA
to use another folder, for example in tests.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    path = Path(os.environ.get("MCP_DASHBOARD_DATA") or REPO_ROOT / "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


def server_dir(server: str) -> Path:
    """A private folder for one server's own files (its log, its index)."""
    path = data_dir() / server
    path.mkdir(parents=True, exist_ok=True)
    return path


def usage_db() -> Path:
    """The token counts shared by all servers and read by the dashboard."""
    return data_dir() / "usage.db"
