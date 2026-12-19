"""The dashboard's tabs, in the order shown.

To add a tab: write a module here with a render(data: PageData) -> str function that
returns one or more ui.section(...) blocks, then add one line to TABS.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..data import PageData
from . import about, daily, local_tools, mcp_servers, models, savings


@dataclass(frozen=True)
class Tab:
    key: str                           # used in the address, e.g. /?tab=daily
    label: str
    render: Callable[[PageData], str]


TABS = [
    Tab("daily", "Daily", daily.render),
    Tab("models", "Models", models.render),
    Tab("savings", "Savings", savings.render),
    Tab("local", "Local tools", local_tools.render),
    Tab("mcp", "MCP servers", mcp_servers.render),
    Tab("about", "About", about.render),
]
BY_KEY = {t.key: t for t in TABS}
