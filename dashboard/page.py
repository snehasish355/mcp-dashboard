"""The page around the tabs: navigation rail, header, time range and number cards."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import model_prices
from .claude_usage import cost
from .data import RANGES, PageData, collect, since, subscribed_on
from .model_prices import PRICES
from .tabs import BY_KEY, TABS
from .tabs.daily import daily_bars, hourly
from .ui import icon, kpi, short, sparkline

STYLE = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
SCRIPT = Path(__file__).with_name("app.js").read_text(encoding="utf-8")


# key, label, the dot shown in the menu (the colors themselves are in style.css)
PALETTES = [("claude", "Claude", "#c15f3c"), ("ocean", "Ocean", "#1f6fc4"), ("forest", "Forest", "#2f7d4a"),
            ("plum", "Plum", "#8a4bb8"), ("rose", "Rose", "#c03d68")]
MODES = [("auto", "Auto"), ("light", "Light"), ("dark", "Dark")]
# the icon on the browser tab: white bars on a terracotta square
FAVICON = "data:image/svg+xml," + quote(
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' "
    "fill='#c15f3c'/><path d='M9 23v-7M16 23V8M23 23v-11' stroke='#fff' stroke-width='3.5' "
    "stroke-linecap='round'/></svg>")
NO_CARDS = {"mcp", "about"}  # tabs that are not about token numbers


def cards(d: PageData) -> str:
    # the small trend line: by hour for today, else by day
    columns = hourly(d.hours, datetime.now()) if d.period == "today" else daily_bars(d.days, d.period)
    trend = [v[0] for *_, v in columns]
    priced = [(m, u) for _, m, u in d.replies if m in PRICES]
    dollars = sum(cost(m, u) for m, u in priced)
    calls = len(d.local)
    # say so when a model has no price, or the total looks complete while it is not
    unpriced = sorted({model_prices.name(m) for _, m, _ in d.replies if m not in PRICES})
    cost_note = (f"Leaves out {', '.join(unpriced)}: no price set" if unpriced
                 else "Not billed with a Claude subscription")
    return (
        "<div class='bento'>"
        + kpi("Claude tokens used", short(d.claude_all),
              f"{d.claude_all:,} tokens: input, output, cache write and cache read", "hero",
              extra=sparkline(trend))
        + kpi("Cost at API price", f"${dollars:,.2f}", cost_note, "wide", "cost")
        + kpi("Local tokens used", short(d.local_all), f"{calls:,} call{'' if calls == 1 else 's'} to local tools",
              "mini", "local")
        + kpi("Claude tokens avoided", short(d.avoided),
              f"Estimate. Without local tools: {short(d.claude_all + d.avoided)}", "mini", "avoided")
        + "</div>"
    )


def theme_menu() -> str:
    """Kept outside .shell, so the 30 second refresh does not close it."""
    modes = "".join(f"<button type='button' data-mode='{key}'>{label}</button>" for key, label in MODES)
    colors = "".join(f"<button type='button' data-color='{key}'><i style='background:{dot}'></i>{label}</button>"
                     for key, label, dot in PALETTES)
    return (f"<div id='theme-menu' class='menu' popover><h2>Mode</h2><div class='modes'>{modes}</div>"
            f"<h2>Color</h2><div class='swatches'>{colors}</div></div>")


def range_labels() -> dict[str, str]:
    """RANGES as shown: "Since renewal" names its day, and is left out if no date is known."""
    labels = dict(RANGES)
    if subscribed_on():
        first = since("renewal")
        labels["renewal"] = f"Since {first.day} {first:%b}"
    else:
        del labels["renewal"]
    return labels


def render(period: str, tab: str = "daily", message: str = "") -> str:
    labels = range_labels()
    if period not in labels:
        period = "all"
    current = BY_KEY.get(tab, TABS[0])
    model_prices.load()
    d = collect(period, message)
    model_prices.refresh_if_due({m for _, m, _ in d.replies})

    ranges = "".join(
        f"<a href='/?range={key}&tab={current.key}' class='{'on' if key == period else ''}'>{label}</a>"
        for key, label in labels.items()
    )
    tabs = "".join(
        f"<a href='/?range={period}&tab={t.key}' data-tab='{t.key}'"
        f"{' class=on aria-current=page' if t is current else ''}><i>{icon(t.key)}</i>{t.label}</a>"
        for t in TABS
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<noscript><meta http-equiv="refresh" content="30; url=/?range={period}&tab={current.key}"></noscript>
<title>Token dashboard</title>
<link rel="icon" href="{FAVICON}">
<script>for (const [key, name] of [["theme", "theme"], ["palette", "palette"]]) {{
  const saved = localStorage.getItem(key); if (saved) document.documentElement.dataset[name] = saved; }}</script>
<style>
{STYLE}</style></head><body class="intro">
<div class="shell">
<aside class="rail"><span class="logo">{icon('logo')}</span>
<nav class="tabs" aria-label="Data">{tabs}</nav></aside>
<main>
<header><div><p class="eyebrow">Token dashboard</p><h1>{current.label}</h1></div>
<div class="controls"><nav class="ranges" aria-label="Time range">{icon('calendar')}{ranges}</nav>
<button type="button" class="round" popovertarget="theme-menu" aria-label="Choose a theme"
 title="Theme">{icon('theme')}</button></div></header>
{'' if current.key in NO_CARDS else cards(d)}
{current.render(d)}<footer class="muted">Updated {datetime.now():%H:%M:%S}. Refreshes every 30 seconds.</footer>
</main></div>
{theme_menu()}
<script>
{SCRIPT}</script>
</body></html>"""
