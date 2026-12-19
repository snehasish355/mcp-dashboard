"""The folders a server may work in: the ALLOWED_ROOTS env var, else its config.json."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .tools import ToolError

log = logging.getLogger("mcp-dashboard.roots")


def load(server_folder: Path) -> list[Path]:
    """ALLOWED_ROOTS (separated by ';') wins, else "allowed_roots" in config.json."""
    env = os.environ.get("ALLOWED_ROOTS", "").strip()
    raw = env.split(os.pathsep) if env else []
    config = server_folder / "config.json"
    if not raw and config.is_file():
        try:
            raw = list(json.loads(config.read_text(encoding="utf-8-sig")).get("allowed_roots", []))
        except (OSError, ValueError) as exc:
            log.error("Could not read config.json: %s", exc)
    return [Path(r.strip().strip('"')).resolve() for r in raw if r.strip()]


def inside(child: Path, root: Path) -> bool:
    try:
        c, r = os.path.normcase(str(child)), os.path.normcase(str(root))
        return os.path.commonpath([c, r]) == r
    except ValueError:  # different drives
        return False


def safe_folder(user_path: str, allowed: list[Path]) -> Path:
    """The real folder for user_path, if it is inside an allowed root."""
    if not allowed:
        raise ToolError("No folders are allowed yet. Set ALLOWED_ROOTS or create config.json.")
    if not user_path or "\x00" in user_path:
        raise ToolError("Invalid path.")
    try:
        path = Path(user_path.strip().strip('"')).expanduser().resolve()  # follows links and '..'
    except (OSError, ValueError, RuntimeError):
        raise ToolError("Invalid path.") from None
    if not any(inside(path, root) for root in allowed):
        raise ToolError(f"Access denied: '{user_path}' is outside the allowed folders.")
    if not path.is_dir():
        raise ToolError(f"Not a folder: {user_path}")
    return path


def safe_file(user_path: str, allowed: list[Path]) -> Path:
    """The real file for user_path, if it is inside an allowed root."""
    if not user_path or "\x00" in user_path:
        raise ToolError("Invalid path.")
    path = Path(user_path.strip().strip('"')).expanduser()
    safe_folder(str(path.parent), allowed)
    try:
        path = path.resolve()  # a link inside an allowed folder may point outside it
    except (OSError, RuntimeError):
        raise ToolError("Invalid path.") from None
    if not any(inside(path, root) for root in allowed):
        raise ToolError(f"Access denied: '{user_path}' is outside the allowed folders.")
    if not path.is_file():
        raise ToolError(f"Not a file: {user_path}")
    return path
