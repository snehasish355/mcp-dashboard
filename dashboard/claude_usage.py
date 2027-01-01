"""Claude's side: token use read from Claude Code's transcripts on this PC, and prices."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

TRANSCRIPTS = Path(os.environ.get("CLAUDE_PROJECTS_DIR", Path.home() / ".claude" / "projects"))
CHARS_PER_TOKEN = 4

CLAUDE_FIELDS = [
    ("input_tokens", "Input"),
    ("output_tokens", "Output"),
    ("cache_creation_input_tokens", "Cache write"),
    ("cache_read_input_tokens", "Cache read"),
]

# API list prices in US$ per million tokens: (input, output, cache read). Checked Dec 2026.
# Cache writes cost 1.25x input (5 minute cache) or 2x input (1 hour cache).
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-opus-5-6": (4.00, 20.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 0.10),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),  # cache read assumed to be a tenth of input
}
MODEL_NAMES = {
    "claude-fable-5-2": "Fable 5.2",
    "claude-opus-5-6": "Opus 5.6",
    "claude-opus-5-5": "Opus 5.5",
    "claude-sonnet-5-6": "Sonnet 5.6",
    "claude-sonnet-5-5": "Sonnet 5.5",
    "claude-haiku-5-5": "Haiku 5.5",
}
HAIKU_LONG_PROMPT = 100_000  # Haiku costs 5x more for prompts longer than this
BIG_OUTPUT_CHARS = 8_000     # a file or command output this big could have gone to the local model
LOCAL_REPLY_CHARS = 1_200    # typical size of the local model's answer

_cache: dict[Path, tuple[tuple, tuple]] = {}  # file -> ((mtime, size), (messages, big outputs))
_lock = threading.Lock()


def read_transcript(path: Path) -> tuple[dict, dict]:
    """Return (replies, big outputs) for one transcript file.

    replies: message id -> (day, model, usage)
    big outputs: tool call id -> (day, model, characters) for large files and command
    outputs that Claude only looked at, so the local model could have read them.
    """
    replies, calls, outputs, edited = {}, {}, {}, set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                row = json.loads(line)
                msg = row["message"]
                content = msg.get("content")
                when = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            day = when.astimezone().date()
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            if row.get("type") == "assistant":
                # "claude-haiku-5-5-20261001" is priced and named as "claude-haiku-5-5"
                model = re.sub(r"-\d{8}$", "", msg.get("model", ""))
                if msg.get("usage") and msg.get("id") and not model.startswith("<"):
                    # one reply is written as several lines: keep it once
                    replies[msg["id"]] = (day, model, msg["usage"])
                for b in blocks:
                    if b.get("type") != "tool_use":
                        continue
                    file = (b.get("input") or {}).get("file_path")
                    if b.get("name") in ("Edit", "Write", "NotebookEdit"):
                        edited.add(file)
                    elif b.get("name") in ("Read", "Bash", "PowerShell"):
                        calls[b.get("id")] = (model, file)
            else:
                for b in blocks:
                    if b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                        result = b.get("content")
                        if isinstance(result, list):  # images are not counted
                            result = "".join(x.get("text", "") for x in result if isinstance(x, dict))
                        if isinstance(result, str) and len(result) >= BIG_OUTPUT_CHARS:
                            outputs[b["tool_use_id"]] = (day, len(result))
    big = {
        call: (day, calls[call][0], min(chars, 100_000))
        for call, (day, chars) in outputs.items()
        # a file that was edited afterwards really did need to be read by Claude
        if calls[call][1] is None or calls[call][1] not in edited
    }
    return replies, big


def read_claude() -> tuple[list, list]:
    """All replies and all big outputs from every transcript. Unchanged files are cached."""
    replies, big = {}, {}
    with _lock:
        for path in TRANSCRIPTS.rglob("*.jsonl"):
            try:
                st = path.stat()
                key = (st.st_mtime, st.st_size)
                if path not in _cache or _cache[path][0] != key:
                    _cache[path] = (key, read_transcript(path))
            except OSError:
                continue
            replies.update(_cache[path][1][0])
            big.update(_cache[path][1][1])
    return list(replies.values()), list(big.values())


def cost(model: str, usage: dict) -> float:
    """What this reply would cost in US$ at API list price for the given model."""
    price_in, price_out, price_read = PRICES[model]
    total_in = int(usage.get("input_tokens") or 0)
    write = int(usage.get("cache_creation_input_tokens") or 0)
    read = int(usage.get("cache_read_input_tokens") or 0)
    output = int(usage.get("output_tokens") or 0)
    write_1h = int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    factor = 5 if "haiku" in model and total_in + write + read > HAIKU_LONG_PROMPT else 1
    total = (total_in * price_in + (write - write_1h) * price_in * 1.25 + write_1h * price_in * 2
             + read * price_read + output * price_out)
    return total * factor / 1_000_000
