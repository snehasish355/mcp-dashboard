"""The local side: tool calls recorded by this project's MCP servers (see common.usage)."""

from __future__ import annotations

from datetime import datetime

from common import usage

from .claude_usage import CHARS_PER_TOKEN


def local_rows() -> list[tuple]:
    """(day, server, tool, model, prompt tokens, output tokens, estimated Claude tokens avoided, hour of the day)."""
    rows = []
    for r in usage.read_all():
        source, returned = r["source_chars"] or 0, r["returned_chars"] or 0
        when = datetime.fromtimestamp(r["ts"] or 0)
        rows.append((
            when.date(), r["server"] or "-", r["tool"] or "-", r["model"] or "-",
            r["prompt_tokens"] or 0, r["output_tokens"] or 0,
            # only calls that read files for Claude can have saved anything
            (source - returned) // CHARS_PER_TOKEN if source else 0,
            when.hour,
        ))
    return rows
