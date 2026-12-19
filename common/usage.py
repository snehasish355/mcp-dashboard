"""Token counting for the dashboard. Only numbers are stored, never file text or prompts.

A server calls, inside a tool:
    add_tokens(model, prompt_tokens, output_tokens)   after each local model call
    add_source(chars)                                 for each file read instead of Claude
The @tool decorator in common.tools starts and saves the count for each call.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from contextvars import ContextVar
from dataclasses import dataclass, field

from . import paths

log = logging.getLogger("mcp-dashboard.usage")

# Never claim more than this per file: Claude would not load a bigger file in one go.
MAX_SOURCE_CHARS = 100_000

COLUMNS = {
    "ts": "REAL", "server": "TEXT", "tool": "TEXT", "model": "TEXT",
    "prompt_tokens": "INTEGER", "output_tokens": "INTEGER",
    "source_chars": "INTEGER", "returned_chars": "INTEGER",
}


@dataclass
class Call:
    models: list[str] = field(default_factory=list)
    prompt: int = 0
    output: int = 0
    source: int = 0


_current: ContextVar[Call | None] = ContextVar("mcp_dashboard_call", default=None)


def start() -> Call:
    call = Call()
    _current.set(call)
    return call


def add_tokens(model: str, prompt_tokens: int, output_tokens: int) -> None:
    call = _current.get()
    if call is None:
        return
    if model and model not in call.models:
        call.models.append(model)
    call.prompt += int(prompt_tokens or 0)
    call.output += int(output_tokens or 0)


def add_source(chars: int) -> None:
    """A file of this size was read locally instead of by Claude."""
    call = _current.get()
    if call is not None:
        call.source += min(int(chars), MAX_SOURCE_CHARS)


def discard_source() -> None:
    """The tool failed, so it saved Claude nothing."""
    call = _current.get()
    if call is not None:
        call.source = 0


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(paths.usage_db(), timeout=5)
    con.execute("CREATE TABLE IF NOT EXISTS usage(ts REAL)")
    have = {row[1] for row in con.execute("PRAGMA table_info(usage)")}
    for name, kind in COLUMNS.items():  # older files lack the newer columns
        if name not in have:
            con.execute(f"ALTER TABLE usage ADD COLUMN {name} {kind}")
    return con


def save(server: str, tool: str, returned_chars: int) -> None:
    """Save the current call. A failure here must never break a tool."""
    call = _current.get() or Call()
    try:
        con = _connect()
        try:
            with con:
                con.execute(
                    "INSERT INTO usage(ts, server, tool, model, prompt_tokens, output_tokens, "
                    "source_chars, returned_chars) VALUES (?,?,?,?,?,?,?,?)",
                    (time.time(), server, tool, "+".join(call.models), call.prompt, call.output,
                     call.source, returned_chars),
                )
        finally:
            con.close()
    except sqlite3.Error as exc:
        log.warning("Could not record usage: %s", exc)
    finally:
        _current.set(None)


def read_all() -> list[dict]:
    """Every recorded call, for the dashboard."""
    db = paths.usage_db()
    if not db.is_file():
        return []
    try:
        con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            have = {row[1] for row in con.execute("PRAGMA table_info(usage)")}
            wanted = [c if c in have else f"NULL AS {c}" for c in COLUMNS]
            rows = con.execute(f"SELECT {', '.join(wanted)} FROM usage").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []
    return [dict(r) for r in rows]
