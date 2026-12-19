"""notion-lock: lock and unlock Notion pages, which the Notion connector cannot do.

Tools: lock_page, unlock_page, page_lock_status. Nothing else on a page can be changed.

The secret of your own Notion integration is read from the NOTION_TOKEN environment
variable. It is never written to a file, logged or returned to Claude.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
from mcp.server.fastmcp import FastMCP

# Claude runs this file directly, so make the project folder importable for `common`.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from common import launcher, paths  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402

SERVER_NAME = "notion-lock"
API = "https://api.notion.com/v1/pages/"
VERSION = "2026-03-11"
NOTION_HOSTS = ("notion.so", "notion.com", "notion.site")

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stderr),
              logging.FileHandler(paths.server_dir(SERVER_NAME) / "server.log", encoding="utf-8")],
)
log = logging.getLogger(SERVER_NAME)

mcp = FastMCP(SERVER_NAME)
tool = make_tool(SERVER_NAME, log)

SETUP = ("NOTION_TOKEN is not set. Ask the user to follow 'Setup' in servers/notion_lock/README.md, "
         "then restart the app. Never ask them to paste the secret into the chat.")


def token() -> str:
    """The environment variable; on Windows also the user's saved one, so a new value
    works without restarting everything."""
    value = os.environ.get("NOTION_TOKEN", "")
    if not value and os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value = str(winreg.QueryValueEx(key, "NOTION_TOKEN")[0])
        except OSError:
            pass
    return value.strip()


def page_id(page: str) -> str:
    """The 32-character id from a Notion link or an id."""
    text = page.strip().strip("<>\"'")
    if "://" in text:
        url = urlparse(text)
        host = url.hostname or ""
        if not any(host == h or host.endswith("." + h) for h in NOTION_HOSTS):
            raise ToolError("That is not a Notion link.")
        # a page opened over a list keeps its own id in ?p=
        text = parse_qs(url.query).get("p", [url.path.rstrip("/").split("/")[-1]])[0]
    found = re.search(r"(?:^|-)([0-9a-fA-F]{32})$|^([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})$", text)
    if not found:
        raise ToolError("Give a Notion page link or page id.")
    return (found.group(1) or found.group(2)).replace("-", "").lower()


def call(method: str, page: str, body: dict | None = None) -> dict:
    secret = token()
    if not secret:
        raise ToolError(SETUP)
    headers = {"Authorization": f"Bearer {secret}", "Notion-Version": VERSION}
    try:
        reply = requests.request(method, API + page_id(page), headers=headers, json=body, timeout=30)
    except requests.RequestException as exc:
        raise ToolError(f"Could not reach Notion: {exc.__class__.__name__}.") from None
    if reply.status_code == 401:
        raise ToolError("Notion refused the secret. Check NOTION_TOKEN.")
    if reply.status_code in (403, 404):
        raise ToolError("Notion did not allow it. Share the page with your integration (on the page: "
                        "... > Connections) and give the integration 'Update content'.")
    try:
        data = reply.json()
    except ValueError:
        raise ToolError(f"Notion gave an unreadable reply ({reply.status_code}).") from None
    if not reply.ok:
        raise ToolError(f"Notion error {reply.status_code}: {str(data.get('message', ''))[:300]}")
    return data


def set_lock(page: str, locked: bool) -> str:
    word = "locked" if locked else "unlocked"
    if call("PATCH", page, {"is_locked": locked}).get("is_locked") is not locked:
        raise ToolError(f"Notion accepted the request but the page is not {word}.")
    return f"The page is now {word}."


@mcp.tool()
@tool
def lock_page(page: str) -> str:
    """Lock a Notion page (link or id) so it cannot be edited in the Notion app.
    Use only when the user asks for it. Edits through the API still work."""
    return set_lock(page, True)


@mcp.tool()
@tool
def unlock_page(page: str) -> str:
    """Unlock a Notion page (link or id). Use only when the user asks for it."""
    return set_lock(page, False)


@mcp.tool()
@tool
def page_lock_status(page: str) -> str:
    """Say whether a Notion page is locked."""
    return "Locked." if call("GET", page).get("is_locked") else "Not locked."


if __name__ == "__main__":
    launcher.start_dashboard()
    mcp.run(transport="stdio")
