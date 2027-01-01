"""Daily tab: a stacked bar per day, and a table by day."""

from __future__ import annotations

import math
from datetime import date, timedelta

from ..data import PageData, since
from ..ui import NOTHING, section, table


def compact(n: int) -> str:
    """At most four characters, so a number fits over a narrow bar: 139M, 9.4M, 517k."""
    for size, unit in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if n >= size * 0.9995:
            value = n / size
            return f"{value:.1f}".removesuffix(".0") + unit if value < 9.95 else f"{value:.0f}{unit}"
    return str(n)


def calendar(days: dict, period: str) -> list:
    """Every day up to today (31 at most), so quiet days show as gaps instead of vanishing."""
    today = date.today()
    first = since(period) if period != "all" else min(days, default=today)
    first = max(first, today - timedelta(days=30))
    return [(day, days.get(day, [0, 0, 0]))
            for day in (first + timedelta(days=i) for i in range((today - first).days + 1))]


def nice(n: int) -> int:
    """The next round number, for the top of the scale."""
    size = 10 ** math.floor(math.log10(n))
    return int(next(m * size for m in (1, 2, 4, 5, 10) if m * size >= n))


def chart(days: dict, period: str = "all") -> str:
    """One stacked bar per day: Claude tokens at the bottom, local tokens on top."""
    recent = calendar(days, period)
    biggest = max((v[0] + v[1] for _, v in recent), default=0)
    if not biggest:
        return NOTHING
    top = nice(biggest)
    bars = ""
    for i, (day, (claude, local, _)) in enumerate(recent):
        total = claude + local
        tip = (f"{day:%a %d %b %Y}&#10;Claude: {claude:,}&#10;Local: {local:,}"
               f"&#10;Total: {total:,}")
        segments = ""
        for kind, value in (("local", local), ("claude", claude)):  # drawn top to bottom
            if value:
                # at least 3px, so a small local share stays visible
                segments += f"<div class='seg {kind}' style='height:max(3px,{value / top * 100:.2f}%)'></div>"
        # every bar carries its number, rounded; exact ones are in the tooltip and table
        label = ""
        if total:
            label = f"<span class='total' style='bottom:calc({total / top * 100:.2f}% + 6px)'>{compact(total)}</span>"
        month = f"<br>{day:%b}" if i == 0 or day.day == 1 else ""
        bars += (
            f"<div class='col' tabindex='0' data-tip='{tip}' aria-label='{tip}'>"
            f"<div class='stack'>{label}{segments}</div><div class='day'>{day.day}{month}</div></div>"
        )
    return (
        "<div class='legend'><span><i class='dot claude'></i>Claude</span>"
        "<span><i class='dot local'></i>Local model</span></div>"
        f"<div class='plot'><div class='axis'><span>{compact(top)}</span><span>{compact(top // 2)}</span>"
        f"<span>0</span></div><div class='scroll newest'><div class='chart'>{bars}</div></div></div>"
        "<p class='muted'>Point at a bar for exact numbers. Local use is often far smaller than "
        "Claude's, so its slice is drawn at least 3 pixels tall.</p>"
    )


def render(d: PageData) -> str:
    by_day = [[day.isoformat(), v[0], v[1], v[0] + v[1], v[2]] for day, v in sorted(d.days.items(), reverse=True)]
    if by_day:
        by_day.append(["Total", d.claude_all, d.local_all, d.claude_all + d.local_all, d.avoided])
    return (section("Tokens per day", chart(d.days, d.period), "daily")
            + section("By day", table(["Day", "Claude used", "Local used", "Total", "Avoided (est.)"], by_day)))
