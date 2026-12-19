"""The pause switch. The dashboard creates a flag file; the server's tools then refuse work."""

from __future__ import annotations

import re

from . import paths


def _flag(server: str):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", server)
    return paths.data_dir() / "paused" / safe


def is_paused(server: str) -> bool:
    return _flag(server).exists()


def set_paused(server: str, paused: bool) -> None:
    flag = _flag(server)
    if paused:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text("Paused from the dashboard.\n", encoding="utf-8")
    else:
        flag.unlink(missing_ok=True)
