# notion-lock

Locks and unlocks Notion pages. The Notion connector cannot do this.

| Tool | What it does |
|---|---|
| `lock_page(page)` | Locks a page, given its link or id |
| `lock_page_tree(page)` | Locks a page and every subpage and database entry under it |
| `unlock_page(page)` | Unlocks it |
| `page_lock_status(page)` | Says whether it is locked |

A lock stops accidental edits **in the Notion app**. Anyone who can edit the page can unlock
it, and programs using the API (including the Notion connector) can still change it.

Locking a page does not lock its subpages, so use `lock_page_tree` to cover a whole section.
A large section can take several minutes. It only reaches pages shared with your integration,
it locks database entries but not the database itself, and there is no unlock for a whole tree.
Start a new session after updating the server so the new tool shows up.

## Dashboard button

The **notion-lock** card on the dashboard's **MCP servers** tab has one button for every page shared with your
integration: **Lock all** while any page is unlocked, **Unlock all** once all are locked.
It asks before changing anything and shows progress.

## Setup

1. Go to <https://www.notion.so/profile/integrations> and create an **internal** integration.
   Give it only **Read content** and **Update content**.
2. On each page you want to lock, choose **... > Connections** and add your integration.
   Adding it to a top page also covers the pages under it.
3. Save the integration's secret as a Windows user variable. Press the Start key, type
   `environment variables`, open **Edit environment variables for your account**, choose
   **New**, and enter the name `NOTION_TOKEN` with the secret as its value.

Do not paste the secret into a chat or a file in this project.

## Register with Claude Code

In PowerShell, one line:

```powershell
claude mcp add notion-lock --scope user -- C:\Projects\mcp-dashboard\.venv\Scripts\python.exe C:\Projects\mcp-dashboard\servers\notion_lock\server.py
```

Start a new session, then ask: "Lock this Notion page: <link>".
