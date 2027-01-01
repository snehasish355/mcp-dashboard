"""Model names and prices, kept in models.properties and refreshed from Anthropic's pricing page.

The page is read once a day, and again within the hour when a model without a price shows up.
Nothing about you is sent: it is a plain request for a public page. Set
MCP_DASHBOARD_PRICE_UPDATE=0 to turn this off and keep the file as you wrote it.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

FILE = Path(os.environ.get("MCP_DASHBOARD_MODELS") or Path(__file__).with_name("models.properties"))
PAGE = "https://platform.claude.com/docs/en/about-claude/pricing.md"
DAY, HOUR = 86_400, 3_600
HEADER = """\
# Claude models and their API list prices, in US$ per million tokens.
# The dashboard updates this file from Anthropic's pricing page, so edits to a model
# listed there are replaced. Set MCP_DASHBOARD_PRICE_UPDATE=0 to stop the updates.
#
# model id = name, input, output, cache read, cache write (5 minutes), cache write (1 hour)
# A ".over_N" line is the price for prompts longer than N tokens.
"""
log = logging.getLogger("mcp-dashboard.prices")

# filled by load(), and only ever added to, so a page being drawn never sees them half empty
PRICES: dict[str, tuple] = {}       # model id -> (input, output, cache read, write 5m, write 1h)
LONG_PRICES: dict[str, tuple] = {}  # model id -> (prompt tokens, the same five prices above that)
MODEL_NAMES: dict[str, str] = {}

_lock = threading.Lock()
_loaded: tuple = ()
_checker: threading.Thread | None = None
_state = {"tried": 0.0, "checked": None, "error": ""}


def read_file(path: Path) -> dict[str, tuple]:
    """key -> (name, five prices). Lines that cannot be read are skipped."""
    entries = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return entries
    for line in lines:
        key, found, value = line.partition("=")
        parts = [p.strip() for p in value.split(",")]
        if line.lstrip().startswith("#") or not found or len(parts) != 6:
            continue
        try:
            entries[key.strip()] = (parts[0], tuple(float(p) for p in parts[1:]))
        except ValueError:
            log.warning("Unreadable price line: %s", line)
    return entries


def load() -> None:
    """Read the file again if it changed."""
    global _loaded
    try:
        stamp = (FILE, FILE.stat().st_mtime_ns)
    except OSError:
        return
    with _lock:
        if stamp == _loaded:
            return
        for key, (name, prices) in read_file(FILE).items():
            model, _, over = key.partition(".over_")
            if over.isdigit():
                LONG_PRICES[model] = (int(over), prices)
            else:
                PRICES[model], MODEL_NAMES[model] = prices, name
        _loaded = stamp


def name(model: str) -> str:
    """The listed name, else one made from the id: claude-sonnet-6-1 is "Sonnet 6.1"."""
    if model in MODEL_NAMES:
        return MODEL_NAMES[model]
    parts = re.fullmatch(r"claude-([a-z]+)-(\d+(?:-\d+)?)", model)
    return f"{parts[1].title()} {parts[2].replace('-', '.')}" if parts else model


def newest(family: str) -> str | None:
    """The highest version of "sonnet", "haiku" and so on that has a price."""
    found = [m for m in PRICES if re.fullmatch(rf"claude-{family}-\d+(-\d+)?", m)]
    return max(found, key=lambda m: [int(n) for n in m.split("-")[2:]], default=None)


def parse_page(text: str) -> dict[str, tuple]:
    """The first table on the pricing page that lists base input prices, as read_file() returns it."""
    wanted = ("base input", "output", "cache hits", "5m cache", "1h cache")
    columns: list[int] = []
    entries = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.lstrip().startswith("|"):
            if entries:
                break
            columns = []
        elif not columns:
            heads = [c.lower() for c in cells]
            found = [next((i for i, h in enumerate(heads) if h.startswith(w)), None) for w in wanted]
            columns = [] if None in found else found
        elif len(cells) > max(columns):
            model = re.match(r"Claude ([A-Z][a-z]+) (\d+(?:\.\d+)?)\b", cells[0])
            prices = [re.match(r"\$(\d+(?:\.\d+)?)\s*/\s*MTok", cells[i]) for i in columns]
            if not model or not all(prices):
                continue
            values = tuple(float(p[1]) for p in prices)
            if not all(0 < v <= 1000 for v in values):
                continue
            key = f"claude-{model[1].lower()}-{model[2].replace('.', '-')}"
            over = re.search(r"prompts over ([\d,]+) tokens", cells[0])
            if over:
                key += f".over_{over[1].replace(',', '')}"
            entries[key] = (f"{model[1]} {model[2]}", values)
    if len(entries) < 3:
        raise ValueError("no price table found on the page")
    return entries


def fetch() -> str:
    request = urllib.request.Request(PAGE, headers={"User-Agent": "mcp-dashboard"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        if not reply.url.startswith("https://platform.claude.com/"):
            raise ValueError("the pricing page moved to another site")
        return reply.read(2_000_000).decode("utf-8")


def update() -> None:
    """Add new models and changed prices to the file. Models no longer listed are kept."""
    try:
        old = read_file(FILE)
        new = {**old, **parse_page(fetch())}
        if new != old:
            lines = [f"{key} = {label}, {', '.join(f'{v:g}' for v in prices)}"
                     for key, (label, prices) in sorted(new.items())]
            draft = FILE.with_suffix(".tmp")
            draft.write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            os.replace(draft, FILE)
        _state.update(checked=datetime.now(), error="")
        load()
    except (OSError, ValueError) as exc:
        log.warning("Could not update prices: %s", exc)
        _state.update(error=str(exc))


def refresh_if_due(models) -> None:
    """Start an update in the background when one is due. The page does not wait for it."""
    global _checker
    if os.environ.get("MCP_DASHBOARD_PRICE_UPDATE", "1") == "0":
        return
    wait = HOUR if _state["error"] or any(m not in PRICES for m in models) else DAY
    with _lock:
        if _state["tried"] and time.monotonic() - _state["tried"] < wait:
            return
        if _checker and _checker.is_alive():
            return
        _state["tried"] = time.monotonic()
        _checker = threading.Thread(target=update, daemon=True)
        _checker.start()


def status() -> str:
    """One sentence for the About tab."""
    if os.environ.get("MCP_DASHBOARD_PRICE_UPDATE", "1") == "0":
        return "Automatic updates are off; prices come from models.properties as it is."
    if _state["error"]:
        return f"The last update did not work ({_state['error']}), so models.properties is used as it is."
    if _state["checked"]:
        return f"Checked against Anthropic's pricing page on {_state['checked']:%d %b at %H:%M}."
    return "Being checked against Anthropic's pricing page."


load()
