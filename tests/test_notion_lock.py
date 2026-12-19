"""Tests for the notion-lock server. Notion is faked; nothing is sent.

Run from the project folder:  .venv\\Scripts\\python tests\\test_notion_lock.py
"""

import atexit
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="notion-lock-test-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ["MCP_DASHBOARD_DATA"] = str(TMP / "data")
os.environ["MCP_DASHBOARD_AUTOSTART"] = "0"
sys.path.insert(0, str(ROOT))

# loaded under its own name: other servers also have a server.py
_spec = importlib.util.spec_from_file_location("notion_lock_server", ROOT / "servers" / "notion_lock" / "server.py")
server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(server)

ID = "1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d"


def reply(status, data):
    return mock.Mock(status_code=status, ok=status < 400, json=mock.Mock(return_value=data))


class NotionLock(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(server, "token", return_value="test-secret")
        p.start()
        self.addCleanup(p.stop)

    def test_page_ids_are_read_from_links(self):
        dashed = f"{ID[:8]}-{ID[8:12]}-{ID[12:16]}-{ID[16:20]}-{ID[20:]}"
        for text in (ID, dashed, f"https://www.notion.so/team/My-Page-{ID}?v=" + "f" * 32,
                     f"https://app.notion.com/p/{ID}", f"https://www.notion.so/list-{'f' * 32}?p={ID}"):
            self.assertEqual(server.page_id(text), ID, text)
        for bad in ("My page", f"https://example.com/{ID}", f"https://evilnotion.so/{ID}", ID + "/../users"):
            with self.assertRaises(server.ToolError, msg=bad):
                server.page_id(bad)

    def test_lock_sends_only_the_lock(self):
        with mock.patch.object(server.requests, "request", return_value=reply(200, {"is_locked": True})) as send:
            self.assertEqual(server.lock_page(ID), "The page is now locked.")
        self.assertEqual(send.call_args.args, ("PATCH", server.API + ID))
        self.assertEqual(send.call_args.kwargs["json"], {"is_locked": True})

    def test_problems_are_explained_without_the_secret(self):
        with mock.patch.object(server.requests, "request", return_value=reply(404, {})):
            self.assertIn("Connections", server.lock_page(ID))
        with mock.patch.object(server.requests, "request", return_value=reply(400, {"message": "bad"})):
            out = server.unlock_page(ID)
        self.assertIn("bad", out)
        self.assertNotIn("test-secret", out)
        with mock.patch.object(server, "token", return_value=""):
            self.assertIn("NOTION_TOKEN is not set", server.lock_page(ID))


if __name__ == "__main__":
    unittest.main()
