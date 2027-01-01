"""Tests for the shared library and the dashboard. They need no Ollama and touch no real data.

Run from the project folder:  .venv\\Scripts\\python tests\\test_dashboard.py
"""

import atexit
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Point everything at a throw-away folder before the modules read their settings.
TMP = Path(tempfile.mkdtemp(prefix="mcp-dashboard-test-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ["MCP_DASHBOARD_DATA"] = str(TMP / "data")
os.environ["CLAUDE_PROJECTS_DIR"] = str(TMP / "transcripts")
os.environ["MCP_DASHBOARD_AUTOSTART"] = "0"
os.environ["MCP_DASHBOARD_PRICE_UPDATE"] = "0"  # no internet, and the real file stays as it is

(TMP / "transcripts" / "demo").mkdir(parents=True)
REPLY = {"type": "assistant", "timestamp": "2026-12-01T10:00:00Z", "message": {
    "id": "msg_1", "model": "claude-sonnet-5-5", "content": [],
    "usage": {"input_tokens": 1000, "output_tokens": 500,
              "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}}
(TMP / "transcripts" / "demo" / "s.jsonl").write_text(
    json.dumps(REPLY) + "\n" + json.dumps(REPLY) + "\n", encoding="utf-8")  # same reply twice

from common import pause, paths, usage  # noqa: E402
from common.tools import ToolError, make_tool  # noqa: E402
from dashboard import app, mcp_admin, model_prices, notion_pages, page, ui  # noqa: E402
from dashboard.claude_usage import cost  # noqa: E402
from dashboard.local_usage import local_rows  # noqa: E402
from dashboard.tabs import TABS, daily, mcp_servers  # noqa: E402

FAKE_SERVERS = [{"name": "ollama-local", "where": "Claude Code", "copies": 1, "connections": [
    {"app": "Claude Code in VS Code", "folder": "C:\\demo", "chat": "<b>chat</b>", "since": "10:00", "pid": 7}],
                 "ours": True, "kind": "program", "state": "running"}]
FAKE_ENGINE = {"running": True, "version": "1.0", "loaded": []}


# never ask the real Notion, whichever test renders the MCP servers tab
FAKE_PAGES = [("a", True), ("b", False)]
notion_pages.search_pages = lambda: list(FAKE_PAGES)


class NotionButton(unittest.TestCase):
    def setUp(self):
        notion_pages._state.update(total=None, unlocked=0, checked=0.0, error="",
                                   job="", done=0, todo=0, result="")

    def render(self, pages):
        with mock.patch.object(notion_pages, "search_pages", return_value=pages):
            return mcp_servers.notion("all")

    def test_one_unlocked_page_offers_lock_all(self):
        html = self.render([("a", True), ("b", False)])
        self.assertIn(">Lock all</button>", html)
        self.assertNotIn(">Unlock all</button>", html)
        self.assertIn("1 of 2 pages are locked", html)

    def test_all_locked_offers_unlock_all(self):
        html = self.render([("a", True), ("b", True)])
        self.assertIn(">Unlock all</button>", html)
        self.assertNotIn(">Lock all</button>", html)

    def test_button_is_inside_the_notion_lock_card(self):
        card = {"name": "notion-lock", "where": "Claude Code", "copies": 0, "connections": [],
                "ours": True, "kind": "program", "state": "waiting"}
        with mock.patch.object(mcp_admin, "server_status", return_value=[card]):
            html = mcp_servers.servers("all")
        self.assertIn(">Lock all</button>", html.split("<article")[1].split("</article>")[0])

    def test_only_pages_that_need_it_are_changed(self):
        server = notion_pages._server()
        with mock.patch.object(notion_pages, "search_pages", return_value=[("a", True), ("b", False)]), \
                mock.patch.object(server, "set_lock") as set_lock:
            notion_pages._state.update(job="Locking")
            notion_pages._run(True)
        set_lock.assert_called_once_with("b", True)
        self.assertEqual(notion_pages._state["result"], "Locked 1 of 1 pages.")
        self.assertEqual((notion_pages._state["unlocked"], notion_pages._state["job"]), (0, ""))


class SharedLibrary(unittest.TestCase):
    def setUp(self):
        paths.usage_db().unlink(missing_ok=True)

    def test_usage_is_recorded_with_server_and_model(self):
        usage.start()
        usage.add_tokens("model-a", 100, 10)
        usage.add_source(500_000)  # capped
        usage.save("demo", "ask_file", 50)
        row = usage.read_all()[-1]
        self.assertEqual((row["server"], row["tool"], row["model"]), ("demo", "ask_file", "model-a"))
        self.assertEqual(row["source_chars"], usage.MAX_SOURCE_CHARS)

    def test_old_usage_file_still_reads(self):
        con = sqlite3.connect(paths.usage_db())
        con.execute("CREATE TABLE usage(ts REAL, tool TEXT, prompt_tokens INTEGER, output_tokens INTEGER, "
                    "source_chars INTEGER, returned_chars INTEGER)")
        con.execute("INSERT INTO usage VALUES (1797600000, 'ask_file', 100, 10, 4000, 200)")
        con.commit()
        con.close()
        day, server, tool, model, *_, saved, _hour = local_rows()[0]
        self.assertEqual((server, tool, model, saved), ("-", "ask_file", "-", 950))

    def test_tool_decorator(self):
        tool = make_tool("demo-tools", mock.Mock())

        @tool
        def works(x: str) -> str:
            usage.add_tokens("m", 1, 1)
            return "done " + x

        @tool
        def fails() -> str:
            raise ToolError("Nice message.")

        self.assertEqual(works("a"), "done a")
        self.assertEqual(fails(), "Nice message.")
        pause.set_paused("demo-tools", True)
        try:
            self.assertIn("paused", works("a"))
        finally:
            pause.set_paused("demo-tools", False)
        self.assertEqual([r["tool"] for r in usage.read_all()], ["works", "fails"])


class Dashboard(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(mcp_admin, "server_status", return_value=FAKE_SERVERS),
                   mock.patch.object(mcp_admin, "ollama_status", return_value=FAKE_ENGINE)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_every_tab_renders_for_every_range(self):
        for period in ("today", "7", "all"):
            for tab in TABS:
                html = page.render(period, tab.key)
                self.assertIn(f"data-tab='{tab.key}' class=on aria-current=page>", html)

    def test_connections_show_who_and_where(self):
        html = page.render("all", "mcp")
        self.assertIn("Claude Code in VS Code", html)
        self.assertIn("&lt;b&gt;chat&lt;/b&gt;", html)  # a chat name is text, never HTML

    def test_connection_app_is_named(self):
        processes = [{"ProcessId": 1, "ParentProcessId": 0, "Name": "Code.exe"},
                     {"ProcessId": 2, "ParentProcessId": 1, "Name": "claude.exe"},
                     {"ProcessId": 3, "ParentProcessId": 2, "Name": "python.exe"}]
        with mock.patch.object(mcp_admin, "_load", return_value={"cwd": "C:\\demo"}):
            found = mcp_admin.connections(processes[2:], processes)[0]
        self.assertEqual((found["app"], found["folder"]), ("Claude Code in VS Code", "C:\\demo"))

    def test_connections_are_hidden_until_asked_for(self):
        card = mcp_servers.servers("all")
        self.assertIn(">Show details</button>", card)
        self.assertIn("class='popup' popover", card)
        before_popup = card.split("class='popup'")[0]
        self.assertNotIn("Claude Code in VS Code", before_popup)

    def test_questions_use_our_dialog_not_the_browsers(self):
        html = ui.button("Stop", "stop", "x", "all", "danger", 'Stop "x" <now>?')
        self.assertIn('data-ask="Stop &quot;x&quot; &lt;now&gt;?"', html)
        self.assertNotIn("onsubmit", html)
        self.assertNotIn("confirm(", page.render("all", "mcp"))

    def test_renewal_is_the_latest_monthly_day(self):
        from datetime import date
        from dashboard.data import last_renewal
        began = date(2026, 1, 31)
        for today, expected in ((date(2026, 12, 19), date(2026, 11, 30)), (date(2026, 12, 31), date(2026, 12, 31)),
                                (date(2027, 1, 5), date(2026, 12, 31)), (date(2026, 1, 31), began)):
            self.assertEqual(last_renewal(began, today), expected, today)

    def test_new_ranges_are_offered(self):
        with mock.patch.dict(os.environ, {"CLAUDE_SUBSCRIPTION_DATE": "2026-07-06"}):
            html = page.render("renewal", "daily")
            self.assertIn("range=30&", html)
            self.assertIn("class='on'>Since 6 ", html)
        with mock.patch.dict(os.environ, {"CLAUDE_SUBSCRIPTION_DATE": "not a date"}):
            self.assertNotIn("range=renewal", page.render("renewal", "daily"))

    def test_theme_menu_offers_every_color_set(self):
        html = page.render("all", "daily")
        for key, *_ in page.PALETTES:
            self.assertIn(f"data-color='{key}'", html)
            if key != "claude":
                self.assertIn(f'[data-palette="{key}"]', page.STYLE)

    def test_duplicate_reply_lines_count_once(self):
        self.assertIn("<td>1,500</td>", page.render("all", "daily"))

    def test_today_is_drawn_hour_by_hour(self):
        from datetime import datetime
        bars = daily.hourly({9: [1500, 0, 0], 14: [2000, 300, 0]}, datetime(2027, 1, 1, 15, 30))
        html = daily.chart(bars)
        self.assertEqual(html.count("class='col'"), 16)  # midnight up to the hour it is now
        self.assertIn("14:00 to 15:00", html)
        self.assertIn(">2.3k</span>", html)
        self.assertIn("Tokens per hour", page.render("today", "daily"))
        self.assertIn("Tokens per day", page.render("7", "daily"))

    def test_prices(self):
        self.assertAlmostEqual(cost("claude-sonnet-5-5", REPLY["message"]["usage"]), 0.007)

    def test_our_servers_are_recognised(self):
        ours = {"command": "python", "args": [str(ROOT / "servers" / "ollama_local" / "server.py")], "url": ""}
        other = {"command": "npx", "args": ["some-package"], "url": ""}
        self.assertTrue(mcp_admin.is_ours(ours))
        self.assertFalse(mcp_admin.is_ours(other))


PRICE_PAGE = """
| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Claude Sonnet 9 | $2 / MTok | $2.50 / MTok | $4 / MTok | $0.10 / MTok<sup>2</sup> | $10 / MTok |
| Claude Mythos 9.1 ([limited](https://example.com)) | $8 / MTok | $10 / MTok | $16 / MTok | $0.20 / MTok | $40 / MTok |
| Claude Haiku 9 (for prompts up to 100,000 tokens) | $0.10 / MTok | $0.125 / MTok | $0.20 / MTok | $0.01 / MTok | $0.50 / MTok |
| Claude Haiku 9 (for prompts over 100,000 tokens) | $0.50 / MTok | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |

| Model | Batch input | Batch output |
| Claude Sonnet 9 | $1 / MTok | $5 / MTok |
"""


class Prices(unittest.TestCase):
    def setUp(self):
        self.file = TMP / "models.properties"
        self.file.write_text("claude-old-1 = Old 1, 1, 2, 0.1, 1.25, 2\n", encoding="utf-8")
        # load() adds to these, so each test gets its own
        for p in (mock.patch.object(model_prices, "FILE", self.file),
                  mock.patch.dict(model_prices.PRICES), mock.patch.dict(model_prices.LONG_PRICES),
                  mock.patch.dict(model_prices.MODEL_NAMES), mock.patch.dict(model_prices._state)):
            p.start()
            self.addCleanup(p.stop)

    def test_new_models_and_prices_are_added_and_old_ones_kept(self):
        with mock.patch.object(model_prices, "fetch", return_value=PRICE_PAGE):
            model_prices.update()
        self.assertEqual(model_prices.PRICES["claude-sonnet-9"], (2, 10, 0.1, 2.5, 4))
        self.assertEqual(model_prices.LONG_PRICES["claude-haiku-9"], (100000, (0.5, 2.5, 0.05, 0.625, 1)))
        self.assertEqual(model_prices.name("claude-mythos-9-1"), "Mythos 9.1")
        self.assertIn("claude-old-1 = Old 1", self.file.read_text(encoding="utf-8"))
        self.assertEqual(model_prices.newest("sonnet"), "claude-sonnet-9")

    def test_a_changed_page_leaves_the_file_alone(self):
        before = self.file.read_bytes()
        with mock.patch.object(model_prices, "fetch", return_value="<html>moved</html>"):
            model_prices.update()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertIn("did not work", self.status_with_updates_on())

    def status_with_updates_on(self):
        with mock.patch.dict(os.environ, {"MCP_DASHBOARD_PRICE_UPDATE": "1"}):
            return model_prices.status()

    def test_a_model_not_listed_yet_still_gets_a_name(self):
        self.assertEqual(model_prices.name("claude-sonnet-12-3"), "Sonnet 12.3")
        self.assertEqual(model_prices.name("something-else"), "something-else")


class Server(unittest.TestCase):
    """The ollama-local server's own logic, with the model calls faked."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "servers" / "ollama_local"))
        import numpy
        import server
        cls.server, cls.numpy = server, numpy

    def setUp(self):
        self.folder = TMP / "project"
        self.folder.mkdir(exist_ok=True)
        fake = lambda texts: self.numpy.ones((len(texts), 4), self.numpy.float32)
        for p in (mock.patch.object(self.server, "ALLOWED_ROOTS", [self.folder.resolve()]),
                  mock.patch.object(self.server, "DB_PATH", TMP / "index.db"),
                  mock.patch.object(self.server, "embed", fake)):
            p.start()
            self.addCleanup(p.stop)

    def test_indexing_one_type_keeps_the_others(self):
        (self.folder / "a.py").write_text("print(1)", encoding="utf-8")
        (self.folder / "b.md").write_text("notes", encoding="utf-8")
        self.server.index_folder(str(self.folder), [".py"])
        self.assertIn("Removed (deleted on disk): 0", self.server.index_folder(str(self.folder), [".md"]))
        (self.folder / "a.py").unlink()
        self.assertIn("Removed (deleted on disk): 1", self.server.index_folder(str(self.folder), [".md"]))


class WebServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.Server(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://localhost:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, token, origin=None):
        data = urllib.parse.urlencode({"token": token, "action": "pause", "name": "x", "range": "all"}).encode()
        request = urllib.request.Request(self.base + "/action", data, {"Origin": origin} if origin else {})
        with mock.patch.object(mcp_admin, "act", return_value="Acted.") as act, \
             mock.patch.object(mcp_admin, "server_status", return_value=FAKE_SERVERS), \
             mock.patch.object(mcp_admin, "ollama_status", return_value=FAKE_ENGINE):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    body = response.read().decode()
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code, act.called
        return body, act.called

    def test_page_loads(self):
        with urllib.request.urlopen(self.base + "/?tab=about", timeout=30) as r:
            self.assertEqual(r.status, 200)

    def test_button_works_with_the_page_token(self):
        body, acted = self.post(ui.FORM_TOKEN)
        self.assertTrue(acted)
        self.assertIn("Acted.", body)

    def test_wrong_token_is_refused(self):
        body, acted = self.post("wrong")
        self.assertFalse(acted)
        self.assertIn("out of date", body)

    def test_other_websites_are_refused(self):
        status, acted = self.post(ui.FORM_TOKEN, origin="http://evil.example")
        self.assertEqual((status, acted), (403, False))


if __name__ == "__main__":
    unittest.main()
