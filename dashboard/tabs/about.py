"""About tab: what the numbers mean."""

from __future__ import annotations

from .. import model_prices
from ..data import PageData
from ..ui import section, table

ABOUT = [
    ["Avoided", "An estimate. It assumes Claude would otherwise have read the whole file (at most 100,000 "
                "characters each), at about 4 characters per token, minus the reply it got. It does not "
                "include the small cost of having the tools available."],
    ["ask_local and searches", "Count as 0 avoided. A negative number means the reply was longer than the file."],
    ["Cache read", "Usually most of the Claude total. It costs much less than input."],
    ["Cost", "What the tokens would cost at API list prices. With a Claude subscription you are not billed this."],
    ["What is counted", "Claude Code on this PC only, not Claude Desktop chats or claude.ai. Local calls made "
                        "from Desktop are counted."],
    ["Since renewal", "From the latest monthly renewal of your subscription, worked out from the date Claude "
                      "Code recorded. If it is wrong, set CLAUDE_SUBSCRIPTION_DATE to YYYY-MM-DD."],
    ["Older days", "Claude Code deletes its records after 30 days unless its cleanupPeriodDays setting says "
                   "otherwise, so All time reaches only as far as the records kept."],
    ["Local history", "Local calls are counted only since this dashboard was added."],
]


def render(d: PageData) -> str:
    return section("What these numbers mean", table(["Term", "Meaning"], ABOUT + [["Prices", model_prices.status()]]), "about")
