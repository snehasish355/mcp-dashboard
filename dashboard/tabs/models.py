"""Models tab: Claude use per model, and per kind of token."""

from __future__ import annotations

import html
from collections import defaultdict

from ..claude_usage import CLAUDE_FIELDS, cost
from ..data import PageData
from ..model_prices import PRICES, name as model_name
from ..ui import NOTHING, section, share, table


def by_model(replies: list) -> str:
    models: dict = defaultdict(lambda: {"replies": 0, "cost": 0.0, **{f: 0 for f, _ in CLAUDE_FIELDS}})
    for _, model, usage in replies:
        m = models[model]
        m["replies"] += 1
        for field, _ in CLAUDE_FIELDS:
            m[field] += int(usage.get(field) or 0)
        if model in PRICES:
            m["cost"] += cost(model, usage)
    total = {name: sum(m[f] for f, _ in CLAUDE_FIELDS) for name, m in models.items()}
    everything = sum(total.values())
    order = sorted(models, key=lambda name: -total[name])
    if not order:
        return NOTHING
    overview = table(
        ["Model", "Share of tokens", "Total tokens", "Replies", "Cost at API price"],
        [[model_name(n), share(total[n], everything), total[n], models[n]["replies"],
          f"${models[n]['cost']:,.2f}" if n in PRICES else "-"] for n in order],
    )
    detail = table(
        ["Model", *[label for _, label in CLAUDE_FIELDS]],
        [[model_name(n), *[models[n][f] for f, _ in CLAUDE_FIELDS]] for n in order],
    )
    top = model_name(order[0])
    return (f"<p>Most used: <b>{html.escape(top)}</b></p>{overview}"
            f"<h3>Tokens by kind, for each model</h3>{detail}")


def render(d: PageData) -> str:
    kinds = table(["Kind", "Share", "Tokens"],
                  [[label, share(d.claude_total[f], d.claude_all), d.claude_total[f]] for f, label in CLAUDE_FIELDS])
    return section("By model", by_model(d.replies), "models") + section("All models, by kind", kinds)
