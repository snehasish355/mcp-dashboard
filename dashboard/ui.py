"""Small HTML building blocks shared by the tabs. Every value is escaped unless it is Html."""

from __future__ import annotations

import html
import json
import secrets

NOTHING = "<p class='muted'>Nothing recorded in this period.</p>"

# A fresh secret each start: the buttons send it back, so other web pages cannot press them.
FORM_TOKEN = secrets.token_urlsafe(24)

# Column headings whose cells hold words, so they are left-aligned like the words.
LEFT_HEADERS = {"Server", "Tool", "Status", "Started by", "Set up in", "Actions", "Version",
                "Models in memory", "Cost", "Meaning", "Share", "Share of tokens", "Local model",
                "What it counts"}

STATES = {  # server state -> (label, style)
    "running": ("Running", "good"),
    "waiting": ("Not running", "idle"),
    "paused": ("Paused", "warn"),
    "stopped": ("Not reachable", "bad"),
    "remote": ("Remote", "idle"),
}


# Small line icons on a 24 x 24 grid: one per tab key, plus the logo and theme button.
ICONS = {
    "logo": "M12 3v6M12 15v6M3 12h6M15 12h6M6 6l3 3M15 15l3 3M18 6l-3 3M9 15l-3 3",
    "theme": "M12 3a9 9 0 1 0 0 18zM12 3a9 9 0 0 1 0 18",
    "daily": "M5 20v-7M12 20V5M19 20v-10",
    "models": "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
    "savings": "M3 7l6 6 4-4 8 8M15 17h6v-6",
    "local": "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
    "mcp": "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
    "about": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 11v6M12 7h.01",
}


def icon(name: str) -> str:
    path = ICONS.get(name, ICONS["about"])
    return f"<svg viewBox='0 0 24 24' aria-hidden='true'><path d='{path}'/></svg>"


def sparkline(values: list[int]) -> str:
    """A small trend line with no axes, for a number card."""
    top = max(values, default=0)
    if len(values) < 2 or not top:
        return ""
    step = 100 / (len(values) - 1)
    line = "L".join(f"{i * step:.1f} {38 - v / top * 34:.1f}" for i, v in enumerate(values))
    return ("<svg class='spark' viewBox='0 0 100 40' preserveAspectRatio='none' aria-hidden='true'>"
            f"<path class='area' d='M{line}L100 40L0 40Z'/><path d='M{line}'/></svg>")


def kpi(title: str, value: str, note: str, kind: str = "", dot: str = "", extra: str = "") -> str:
    """A large number card."""
    mark = f"<i class='dot {dot}'></i>" if dot else ""
    return (f"<div class='kpi {kind}'><div class='label'>{mark}{html.escape(title)}</div>"
            f"<div class='value'>{html.escape(value)}</div><div class='note'>{html.escape(note)}</div>{extra}</div>")


class Html(str):
    """A table cell that is already safe HTML."""


def section(title: str, body: str) -> str:
    return f"<section>\n<h2>{html.escape(title)}</h2>\n{body}\n</section>\n"


def table(headers: list[str], rows: list[list]) -> str:
    if not rows:
        return NOTHING
    head = "".join(
        f"<th{' class=text' if h in LEFT_HEADERS else ''}>{html.escape(h)}</th>" for h in headers
    )
    body = ""
    for row in rows:
        cells = ""
        for v in row:
            if isinstance(v, int):
                cells += f"<td>{v:,}</td>"
            elif isinstance(v, Html):
                left = "badge" in v or "actions" in v
                cells += f"<td{' class=text' if left else ''}>{v}</td>"
            else:
                right = str(v).startswith("$") or v == "-"
                cells += f"<td{'' if right else ' class=text'}>{html.escape(str(v))}</td>"
        body += f"<tr>{cells}</tr>"
    return f"<div class='scroll'><table><tr>{head}</tr>{body}</table></div>"


def short(n: int) -> str:
    """1234567 -> 1.2M"""
    for size, unit in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if abs(n) >= size:
            return f"{n / size:.1f}{unit}"
    return str(n)


def _track(pct: float, label: str) -> Html:
    return Html(f"<div class='share'><span class='track'><span style='width:{pct:.1f}%'></span></span>"
                f"<b>{html.escape(label)}</b></div>")


def share(part: int, whole: int) -> Html:
    """A percentage with a bar."""
    pct = part / whole * 100 if whole else 0
    return _track(pct, "under 1%" if 0 < pct < 1 else f"{pct:.0f}%")


def bar(value: float, most: float) -> Html:
    """A cost with a bar, so options can be compared at a glance."""
    return _track(value / most * 100 if most else 0, f"${value:,.2f}")


def tile(title: str, value: str, note: str, kind: str) -> str:
    return (f"<div class='tile {kind}'><div class='muted'>{html.escape(title)}</div>"
            f"<div class='big'>{html.escape(value)}</div><div class='muted'>{html.escape(note)}</div></div>")


def badge(state: str) -> Html:
    label, style = STATES[state]
    return Html(f"<span class='badge {style}'>{label}</span>")


def button(label: str, action: str, name: str, period: str, style: str = "", ask: str = "") -> str:
    """A button that posts an action to /action. With ask, the browser asks to confirm first."""
    # as a JSON string, so a quote in the question cannot break the script
    confirm = f' onsubmit="return confirm({html.escape(json.dumps(ask))})"' if ask else ""
    fields = {"token": FORM_TOKEN, "action": action, "name": name, "range": period}
    hidden = "".join(f"<input type='hidden' name='{k}' value='{html.escape(v, quote=True)}'>"
                     for k, v in fields.items())
    return (f"<form method='post' action='/action'{confirm}>{hidden}"
            f"<button class='{style}'>{html.escape(label)}</button></form>")
