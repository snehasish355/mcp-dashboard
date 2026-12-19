# Adding a new MCP server

Each MCP server lives in its own folder under `servers\`. If it uses the shared code in
`common\`, the dashboard picks it up with no changes to the dashboard:

| You get | How |
|---|---|
| Listed on the **MCP servers** tab, with its status | The dashboard reads the Claude Code and Claude Desktop configs |
| A **Pause** button that works | Its `server.py` is inside this project, and its tools use `make_tool` |
| Its calls on the **Local tools** tab and in the token totals | `make_tool` records one row per call in `data\usage.db` |
| The dashboard starts when Claude starts the server | `launcher.start_dashboard()` (optional) |

## 1. Make the folder

Folder names use `_`, server names use `-`. For a server called `date-tools`:

```text
servers\
  date_tools\
    server.py
    README.md      what the tools do and how to test them
```

## 2. Write `server.py`

This is a complete, working server. Copy it and replace the tool.

```python
"""date-tools: small date helpers for Claude."""

from __future__ import annotations

import logging
import sys
from datetime import date
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from common import launcher, paths  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402

SERVER_NAME = "date-tools"
DATA_DIR = paths.server_dir(SERVER_NAME)  # data\date-tools\, never uploaded to Git

# Log to a file and stderr only. Never print(): stdout carries the MCP messages.
logging.basicConfig(
    level=logging.INFO,
    handlers=[logging.StreamHandler(sys.stderr),
              logging.FileHandler(DATA_DIR / "server.log", encoding="utf-8")],
)
log = logging.getLogger(SERVER_NAME)

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)  # pause, error messages and usage counting


@mcp.tool()
@tool
def days_between(start: str, end: str) -> str:
    """Number of days from start to end. Dates are written YYYY-MM-DD."""
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        raise ToolError("Write both dates as YYYY-MM-DD, for example 2026-12-31.") from None
    return f"{(last - first).days} days"


if __name__ == "__main__":
    launcher.start_dashboard()  # leave this out if the server should not start the dashboard
    mcp.run(transport="stdio")
```

The rules:

- **Decorator order matters:** `@mcp.tool()` on top, then `@tool`.
- **Every tool returns a string.** For an error the user should see, raise `ToolError`
  with a short, helpful message. Any other error is logged and Claude gets a general message.
- **Never `print()`.** Use `log`.
- **Write files only in `DATA_DIR`.** The whole `data\` folder is ignored by Git.
- If a tool calls a local model, call `usage.add_tokens(model, prompt_tokens, output_tokens)`
  after each call (from `common import usage`).
- If a tool reads a file so that Claude does not have to, call `usage.add_source(len(text))`.
  The dashboard uses this to estimate the Claude tokens avoided.
- **If it reads the user's files,** only allow folders the user chose. Copy the
  `ALLOWED_ROOTS` check from `servers\ollama_local\server.py`, or move it into `common\`
  so both servers share it.
- Add any new package to `requirements.txt`, then run
  `.\.venv\Scripts\python -m pip install -r requirements.txt`.

## 3. Test it

Copy `tests\smoke_ollama_local.py` to `tests\smoke_date_tools.py`, point `SERVER` at the
new file, and replace the list of steps with calls to your tools. The test sets
`MCP_DASHBOARD_DATA` to a temporary folder, so it does not change your real numbers.
Also run `tests\test_dashboard.py` to check nothing else broke.

## 4. Register it

Claude Code, in PowerShell (one line):

```powershell
claude mcp add date-tools --scope user -- C:\Projects\mcp-dashboard\.venv\Scripts\python.exe C:\Projects\mcp-dashboard\servers\date_tools\server.py
```

Claude Desktop: add an entry next to `ollama-local` in `claude_desktop_config.json`, then
quit Claude Desktop from the system tray and open it again.

```json
"date-tools": {
  "command": "C:\\Projects\\mcp-dashboard\\.venv\\Scripts\\python.exe",
  "args": ["C:\\Projects\\mcp-dashboard\\servers\\date_tools\\server.py"]
}
```

Open a new Claude session. The server now shows on the dashboard's **MCP servers** tab.

## 5. Document it

Add a line for the server to the table in the main [README](../README.md), and write its
`README.md` with its tools, settings and how to test it.
