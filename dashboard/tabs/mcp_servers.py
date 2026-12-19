"""MCP servers tab: the local MCP servers and the Ollama engine, with their buttons."""

from __future__ import annotations

import html

from common import pause

from .. import mcp_admin, notion_pages
from ..data import PageData
from ..ui import STATES, Html, badge, button, icon, section, table


def who(connections: list[dict]) -> str:
    """One line per open connection: the app, its project folder, the chat, and since when."""
    rows = ""
    for c in connections:
        where = f"<div class='path'>{html.escape(c['folder'])}</div>" if c["folder"] else ""
        chat = f"<div>Chat: {html.escape(c['chat'])}</div>" if c["chat"] else ""
        since = f"since {c['since']} · " if c["since"] else ""
        rows += (f"<li><b>{html.escape(c['app'])}</b>{where}{chat}"
                 f"<div class='muted'>{html.escape(since)}process {c['pid']}</div></li>")
    return f"<ul class='who' aria-label='Who is connected'>{rows}</ul>" if rows else ""


def details_popup(key: str, name: str, connections: list[dict]) -> tuple[str, str]:
    """A "Show details" button and the popup it opens. The browser handles opening and closing."""
    if not connections:
        return "", ""
    opener = f"<button type='button' class='small' popovertarget='{key}'>Show details</button>"
    popup = (f"<div id='{key}' class='popup' popover role='dialog' aria-labelledby='{key}-title'>"
             f"<div class='top'><h2 id='{key}-title'>{html.escape(name)} connections</h2>"
             f"<button type='button' popovertarget='{key}' popovertargetaction='hide'>Close</button></div>"
             f"{who(connections)}</div>")
    return opener, popup


def servers(period: str) -> str:
    cards = ""
    for number, s in enumerate(mcp_admin.server_status()):
        name, buttons = s["name"], ""
        if s["ours"]:
            buttons += (button("Resume", "resume", name, period, "go") if s["state"] == "paused"
                        else button("Pause", "pause", name, period))
        if s["copies"]:
            buttons += button("Stop", "stop", name, period, "danger",
                              "Stop this server? Open Claude chats lose its tools until you start a new session.")
        facts = [("Type", s["kind"].capitalize()), ("Set up in", s["where"])]
        if s["kind"] == "program":
            facts.append(("Open connections", str(s["copies"])))
        opener, popup = details_popup(f"who-{number}", name, s["connections"])
        details = "".join(f"<dt>{k}</dt><dd>{html.escape(v)}{opener if k == 'Open connections' else ''}</dd>"
                          for k, v in facts)
        buttons = buttons or "<span class='muted'>Nothing to control from here</span>"
        cards += (f"<article class='server {STATES[s['state']][1]}'>"
                  f"<div class='top'><h3><span class='chip'>{icon('server')}</span>{html.escape(name)}</h3>"
                  f"{badge(s['state'])}</div>"
                  f"<dl>{details}</dl>{notion(period) if name == notion_pages.SERVER_NAME else ''}"
                  f"{popup}<div class='actions'>{buttons}</div></article>")
    if not cards:
        return "<p class='muted'>No local MCP servers are set up.</p>"
    close = button("Close this dashboard", "close", "", period, "danger",
                   "Close the dashboard? It starts again with your next Claude session.")
    return (f"<div class='servers'>{cards}</div>"
            "<p class='callout'><b>Not running</b> is normal: Claude starts a program server itself when a "
            "session needs it, so there is no Start button. <b>Pause</b> is offered for the servers in this "
            "project: their tools refuse work without being disconnected. Cloud connectors (Gmail, Notion "
            "and so on) are not listed.</p>"
            f"<div class='actions end'>{close}</div>")


def engine(period: str) -> str:
    s = mcp_admin.ollama_status()
    if s["running"]:
        control = button("Stop Ollama", "ollama-stop", "", period, "danger",
                         "Stop Ollama? The local tools will not work until you start it again.")
    else:
        control = button("Start Ollama", "ollama-start", "", period, "go")
    return table(["Status", "Version", "Models in memory", "Actions"], [[
        badge("running" if s["running"] else "waiting"), s["version"] or "-",
        ", ".join(s["loaded"]) or "none", Html(f"<div class='actions'>{control}</div>"),
    ]])


def notion(period: str) -> str:
    """One button for all pages: Lock all while any page is unlocked, else Unlock all."""
    if pause.is_paused(notion_pages.SERVER_NAME):
        return "<p class='muted'>notion-lock is paused. Press Resume to use Lock all.</p>"
    s = notion_pages.status()
    if s["job"]:
        progress = f"{s['done']} of {s['todo']} pages" if s["todo"] else "finding pages"
        return f"<p class='notice'>{s['job']}: {progress}. This page updates every 30 seconds.</p>"
    lines = f"<p class='notice'>{html.escape(s['result'])}</p>" if s["result"] else ""
    if s["error"]:
        return lines + f"<p class='muted'>{html.escape(s['error'])}</p>"
    if s["total"] is None:
        return lines + "<p class='muted'>Checking Notion. This page updates in a moment.</p>"
    if not s["total"]:
        return lines + "<p class='muted'>No pages are shared with your Notion integration.</p>"
    total, unlocked = s["total"], s["unlocked"]
    if unlocked:
        control = button("Lock all", "notion-lock-all", "", period, "go",
                         f"Lock {unlocked} unlocked Notion pages?")
    else:
        control = button("Unlock all", "notion-unlock-all", "", period, "danger",
                         f"Unlock all {total} Notion pages? They can then be edited by accident.")
    return (f"{lines}<p>{total - unlocked} of {total} pages are locked.</p>"
            f"<div class='actions'>{control}</div>")


def render(d: PageData) -> str:
    notice = f"<p class='notice'>{html.escape(d.message)}</p>" if d.message else ""
    return (section("Local MCP servers", notice + servers(d.period), "mcp")
            + section("Ollama engine", engine(d.period), "engine"))
