"""Everything the tabs show, gathered once per page view."""

from __future__ import annotations

import calendar
import json
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .claude_usage import CLAUDE_FIELDS, read_claude
from .local_usage import local_rows

RANGES = {"today": "Today", "7": "Last 7 days", "30": "Last 30 days", "renewal": "Since renewal",
          "all": "All time"}
CLAUDE_CONFIG = Path.home() / ".claude.json"  # Claude Code notes there when the subscription began


@dataclass
class PageData:
    period: str          # a key of RANGES
    message: str         # the result of the last button press, if any
    replies: list        # Claude replies: (day, model, usage)
    big: list            # big outputs Claude only read: (day, model, characters)
    claude_total: dict   # usage field -> tokens
    claude_all: int
    local: list          # local tool calls, see local_rows()
    local_all: int
    avoided: int
    days: dict           # day -> [Claude tokens, local tokens, avoided]
    tools: dict          # (server, tool, model) -> [calls, tokens in, tokens out, avoided]
    hours: dict          # hour of today -> [Claude tokens, local tokens, avoided]

    @property
    def project(self) -> bool:
        """Whether there is enough history to estimate 30 days (one day is too little)."""
        return self.period != "today"


def subscribed_on() -> date | None:
    """The CLAUDE_SUBSCRIPTION_DATE variable (YYYY-MM-DD), else the date Claude Code recorded."""
    try:
        text = os.environ.get("CLAUDE_SUBSCRIPTION_DATE", "").strip()
        if text:
            return date.fromisoformat(text)
        account = json.loads(CLAUDE_CONFIG.read_text(encoding="utf-8-sig"))["oauthAccount"]
        return datetime.fromisoformat(account["subscriptionCreatedAt"].replace("Z", "+00:00")).astimezone().date()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def last_renewal(began: date, today: date) -> date:
    """The latest monthly renewal up to today. A day such as the 31st moves to a short month's end."""
    def in_month(year: int, month: int) -> date:
        return date(year, month, min(began.day, calendar.monthrange(year, month)[1]))

    this_month = in_month(today.year, today.month)
    if this_month > today:
        before = today.replace(day=1) - timedelta(days=1)
        this_month = in_month(before.year, before.month)
    return max(this_month, began)


def since(period: str) -> date:
    """The first day a range covers."""
    today = date.today()
    if period == "renewal":
        began = subscribed_on()
        return last_renewal(began, today) if began else date.min
    days = {"today": 1, "7": 7, "30": 30}.get(period)
    return today - timedelta(days=days - 1) if days else date.min


def collect(period: str, message: str = "") -> PageData:
    start = since(period)
    replies, big = read_claude()
    replies = [r for r in replies if r[0] >= start]
    big = [b for b in big if b[0] >= start]
    local = [r for r in local_rows() if r[0] >= start]

    claude: dict = defaultdict(lambda: defaultdict(int))
    for day, _, usage in replies:
        for field, _ in CLAUDE_FIELDS:
            claude[day][field] += int(usage.get(field) or 0)
    claude_total = {f: sum(v[f] for v in claude.values()) for f, _ in CLAUDE_FIELDS}

    tools: dict = defaultdict(lambda: [0, 0, 0, 0])
    days: dict = defaultdict(lambda: [0, 0, 0])
    hours: dict = defaultdict(lambda: [0, 0, 0])
    today = date.today()
    for day, server, tool, model, prompt, output, saved, hour in local:
        if day == today:
            hours[hour][1] += prompt + output
            hours[hour][2] += saved
        for i, value in enumerate((1, prompt, output, saved)):
            tools[(server, tool, model)][i] += value
        days[day][1] += prompt + output
        days[day][2] += saved
    for day, _, usage in replies:
        if day == today:
            hours[usage.get("hour", 0)][0] += sum(int(usage.get(field) or 0) for field, _ in CLAUDE_FIELDS)
    for day, v in claude.items():
        days[day][0] += sum(v.values())

    return PageData(
        period=period, message=message, replies=replies, big=big,
        claude_total=claude_total, claude_all=sum(claude_total.values()),
        local=local, local_all=sum(r[4] + r[5] for r in local), avoided=sum(r[6] for r in local),
        days=dict(days), tools=dict(tools), hours=dict(hours),
    )
