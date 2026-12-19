"""Everything the tabs show, gathered once per page view."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .claude_usage import CLAUDE_FIELDS, read_claude
from .local_usage import local_rows

RANGES = {"today": "Today", "7": "Last 7 days", "all": "All time"}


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

    @property
    def project(self) -> bool:
        """Whether there is enough history to estimate 30 days (one day is too little)."""
        return self.period != "today"


def since(period: str) -> date:
    return {"today": date.today(), "7": date.today() - timedelta(days=6)}.get(period, date.min)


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
    for day, server, tool, model, prompt, output, saved in local:
        for i, value in enumerate((1, prompt, output, saved)):
            tools[(server, tool, model)][i] += value
        days[day][1] += prompt + output
        days[day][2] += saved
    for day, v in claude.items():
        days[day][0] += sum(v.values())

    return PageData(
        period=period, message=message, replies=replies, big=big,
        claude_total=claude_total, claude_all=sum(claude_total.values()),
        local=local, local_all=sum(r[4] + r[5] for r in local), avoided=sum(r[6] for r in local),
        days=dict(days), tools=dict(tools),
    )
