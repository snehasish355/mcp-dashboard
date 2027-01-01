"""Savings tab: what a cheaper Claude model, or more use of the local model, could have saved."""

from __future__ import annotations

from datetime import date

from ..claude_usage import BIG_OUTPUT_CHARS, CHARS_PER_TOKEN, LOCAL_REPLY_CHARS, cost
from ..data import PageData
from ..model_prices import PRICES, name, newest
from ..ui import NOTHING, bar, section, short, table, tile

CHEAPER = ("sonnet", "haiku")  # compared with the newest priced model of each


def savings(d: PageData) -> str:
    priced = [(day, m, u) for day, m, u in d.replies if m in PRICES]
    if not priced:
        return NOTHING
    # turn the chosen period into a 30 day figure; one day is too little to guess from
    calendar_days = (date.today() - min(day for day, _, _ in priced)).days + 1
    month = 30 / max(calendar_days, 7)
    project = d.project

    actual = sum(cost(m, u) for _, m, u in priced)
    options = [("What you actually used", actual)]
    saved_with = {}
    for family in CHEAPER:
        target = newest(family)
        if target:
            # only move work down to a cheaper model, never up
            value = sum(min(cost(m, u), cost(target, u)) for _, m, u in priced)
            options.append((f"Nothing dearer than {name(target)}", value))
            saved_with[family] = actual - value

    tokens, dollars = 0, 0.0
    for _, model, chars in d.big:
        saved = max(chars - LOCAL_REPLY_CHARS, 0) // CHARS_PER_TOKEN
        tokens += saved
        if model in PRICES:
            dollars += saved * PRICES[model][3] / 1_000_000

    def note(value: float) -> str:
        return f"about ${value * month:,.2f} per 30 days" if project else "today only"

    sonnet, haiku = saved_with.get("sonnet", 0), saved_with.get("haiku", 0)
    tiles = (
        tile("Use Sonnet instead of Opus", f"${sonnet:,.2f}", note(sonnet), "claude")
        + tile("Use Haiku for everything", f"${haiku:,.2f}", note(haiku) + ", best case", "claude")
        + tile("Use the local model more", f"{short(tokens)} tokens", f"${dollars:,.2f}, " + note(dollars), "local")
    )

    headers = ["If you had used", "Cost", "Saved"] + (["Cost per 30 days", "Saved per 30 days"] if project else [])
    rows = []
    for i, (label, value) in enumerate(options):
        row = [label, bar(value, actual), f"${actual - value:,.2f}" if i else "-"]
        if project:
            row += [f"${value * month:,.2f}", f"${(actual - value) * month:,.2f}" if i else "-"]
        rows.append(row)

    local = [["Big files and outputs Claude only read", len(d.big)],
             ["Tokens saved", tokens], ["Money saved", f"${dollars:,.2f}"]]
    local_headers = ["Using the local model more", "In this period"]
    if project:
        local_headers.append("Per 30 days")
        for row, value in zip(local, [int(len(d.big) * month), int(tokens * month), f"${dollars * month:,.2f}"]):
            row.append(value)

    hint = "" if project else "<p class='muted'>Choose <b>Last 7 days</b> or <b>All time</b> for 30 day estimates.</p>"
    return (
        f"<div class='tiles'>{tiles}</div>{hint}"
        "<h3>A cheaper Claude model</h3>" + table(headers, rows) +
        "<p class='callout'>A cheaper model uses about the same tokens but costs less. A smaller model may "
        "need more tries or give worse results, so these are the most you could save.</p>"
        "<h3>The local model (MCP)</h3>" + table(local_headers, local) +
        f"<p class='callout local'>A rough estimate. It counts files and command outputs over "
        f"{BIG_OUTPUT_CHARS:,} characters that Claude read and did not edit, replaced by a short local "
        "answer. Only the first read is counted.</p>"
    )


def render(d: PageData) -> str:
    return section("What you could save", savings(d), "savings")
