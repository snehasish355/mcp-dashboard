"""Local tools tab: calls to this project's MCP servers, by server, tool and model."""

from __future__ import annotations

import html

from common.paths import REPO_ROOT

from ..data import PageData
from ..ui import section, table

EXAMPLE_FILE = REPO_ROOT / "servers" / "ollama_local" / "server.py"


def render(d: PageData) -> str:
    if not d.tools:
        body = ("<div class='empty'><b>No local tool calls in this period yet.</b>"
                "<p>Start a new Claude Code session, then ask:</p>"
                f"<code>Use ask_file on {html.escape(str(EXAMPLE_FILE))}: how are paths checked?</code>"
                "</div>")
    else:
        body = table(
            ["Server", "Tool", "Local model", "Calls", "Tokens in", "Tokens out", "Avoided (est.)"],
            [[*key, *v] for key, v in sorted(d.tools.items())],
        )
    return section("Local model, by tool", body, "local")
