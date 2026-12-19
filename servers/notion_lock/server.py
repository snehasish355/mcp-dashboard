"""notion-lock: lock and unlock Notion pages, which the Notion connector cannot do.

Tools: lock_page, lock_page_tree, unlock_page, page_lock_status. The only thing ever
changed on a page is its lock. lock_page_tree also reads blocks and databases to find subpages.

The secret of your own Notion integration is read from the NOTION_TOKEN environment
variable. It is never written to a file, logged or returned to Claude.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import time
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
BASE = "https://api.notion.com/v1/"
API = BASE + "pages/"
VERSION = "2026-03-11"
NOTION_HOSTS = ("notion.so", "notion.com", "notion.site")
RETRY_STATUSES = (429, 502, 503, 504, 529)
TRIES = 5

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
    return request(method, API + page_id(page), body)


def request(method: str, url: str, body: dict | None = None, params: dict | None = None) -> dict:
    secret = token()
    if not secret:
        raise ToolError(SETUP)
    headers = {"Authorization": f"Bearer {secret}", "Notion-Version": VERSION}
    for attempt in range(TRIES):
        try:
            reply = requests.request(method, url, headers=headers, json=body, params=params, timeout=30)
        except requests.RequestException as exc:
            raise ToolError(f"Could not reach Notion: {exc.__class__.__name__}.") from None
        if reply.status_code not in RETRY_STATUSES or attempt == TRIES - 1:
            break
        try:
            wait = float(reply.headers.get("Retry-After", ""))
        except ValueError:
            wait = 2.0 ** attempt
        time.sleep(min(wait, 60.0))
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


def results(method: str, url: str):
    """Every item of a paged Notion list."""
    more: dict = {"page_size": 100}
    while True:
        data = request(method, url, body=more) if method == "POST" else request(method, url, params=more)
        yield from data.get("results", [])
        if not data.get("has_more"):
            return
        more = {"page_size": 100, "start_cursor": data["next_cursor"]}


def children(block: str, problems: list[str]):
    """Ids of the pages directly inside a page: subpages (also inside toggles, columns
    and so on) and database entries. What cannot be read is added to `problems`."""
    try:
        for item in results("GET", f"{BASE}blocks/{block}/children"):
            if item["type"] == "child_page":
                yield item["id"]
            elif item["type"] == "child_database":
                try:
                    for source in request("GET", f"{BASE}databases/{item['id']}").get("data_sources", []):
                        for row in results("POST", f"{BASE}data_sources/{source['id']}/query"):
                            if row.get("object") == "page":
                                yield row["id"]
                except ToolError as exc:
                    problems.append(f"database {item['id']}: {exc}")
            elif item.get("has_children"):
                yield from children(item["id"], problems)
    except ToolError as exc:
        problems.append(f"contents of {block}: {exc}")


def lock_tree(page: str) -> str:
    root = page_id(page)
    # a bad secret or an unshared top page should fail at once, with its own message
    call("GET", root)
    todo, seen, problems = [root], set(), []
    locked = already = 0
    while todo:
        current = todo.pop().replace("-", "")
        if current in seen:
            continue
        seen.add(current)
        try:
            if call("GET", current).get("is_locked"):
                already += 1
            else:
                set_lock(current, True)
                locked += 1
        except ToolError as exc:
            problems.append(f"page {current}: {exc}")
        todo.extend(children(current, problems))
    lines = [f"Checked {len(seen)} pages: locked {locked}, {already} were already locked."]
    if problems:
        lines.append(f"{len(problems)} problems, so some pages may still be unlocked:")
        lines += problems[:10]
    return "\n".join(lines)


@mcp.tool()
@tool
def lock_page(page: str) -> str:
    """Lock a Notion page (link or id) so it cannot be edited in the Notion app.
    Use only when the user asks for it. Edits through the API still work."""
    return set_lock(page, True)


@mcp.tool()
@tool
def lock_page_tree(page: str) -> str:
    """Lock a page AND every subpage and database entry under it (link or id of the top
    page). Use only when the user asks to lock subpages too. Can take several minutes."""
    return lock_tree(page)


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
