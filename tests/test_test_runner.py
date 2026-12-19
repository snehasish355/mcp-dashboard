"""Tests for the test-runner server. They run a tiny sample project; no real data is touched.

Run from the project folder:  .venv\\Scripts\\python tests\\test_test_runner.py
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
TMP = Path(tempfile.mkdtemp(prefix="test-runner-test-")).resolve()
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ["MCP_DASHBOARD_DATA"] = str(TMP / "data")
os.environ["MCP_DASHBOARD_AUTOSTART"] = "0"
sys.path[:0] = [str(ROOT), str(ROOT / "servers" / "test_runner")]

import runners  # noqa: E402
from common import usage  # noqa: E402

# loaded under its own name: ollama-local also has a server.py
_spec = importlib.util.spec_from_file_location("test_runner_server", ROOT / "servers" / "test_runner" / "server.py")
server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(server)

PROJECT = TMP / "work" / "app"


class Runner(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP / "work", ignore_errors=True)
        (PROJECT / "tests").mkdir(parents=True)
        p = mock.patch.object(server, "ALLOWED_ROOTS", [TMP / "work"])
        p.start()
        self.addCleanup(p.stop)

    def write(self, body: str):
        (PROJECT / "tests" / "test_demo.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_one(self):\n        " + body + "\n",
            encoding="utf-8")

    def test_passing_and_failing_runs(self):
        self.write("self.assertEqual(1, 1)")
        self.assertTrue(server.run_tests(str(PROJECT)).startswith("PASSED: python"))
        self.write("self.assertEqual(1, 2, 'numbers differ')")
        reply = server.run_tests(str(PROJECT))
        self.assertTrue(reply.startswith("FAILED"))
        self.assertIn("numbers differ", reply)
        self.assertGreater(usage.read_all()[-1]["source_chars"], 0)

    def test_a_run_that_takes_too_long_is_stopped(self):
        self.write("import time; time.sleep(60)")
        self.assertTrue(server.run_tests(str(PROJECT), timeout_seconds=10).startswith("STOPPED"))

    def test_refuses_outside_folders_and_odd_filters(self):
        self.assertIn("Access denied", server.run_tests(str(TMP)))
        self.write("pass")
        for bad in ("a & calc", "-Dfoo=1", "x\ny"):
            self.assertIn("may hold", server.run_tests(str(PROJECT), only=bad), bad)

    def test_projects_are_recognised(self):
        work = TMP / "work"
        for name, file, text in (("j", "pom.xml", "<project/>"), ("g", "build.gradle.kts", "com.android"),
                                 ("n", "package.json", '{"scripts": {"test": "jest"}}'),
                                 ("plain", "package.json", '{"scripts": {}}')):
            (work / name).mkdir()
            (work / name / file).write_text(text, encoding="utf-8")
        self.write("pass")
        found = {folder.name: kinds for folder, kinds in runners.find_projects(work)}
        self.assertEqual(found, {"app": ["python"], "g": ["gradle"], "j": ["maven"], "n": ["node"]})
        self.assertTrue(runners.is_android(work / "g"))

    def test_python_error_message_is_kept(self):
        output = ("ERROR: test_x\nTraceback (most recent call last):\n" + "  frame\n" * 20
                  + "AttributeError: no attribute 'embed'\n")
        self.assertIn("no attribute 'embed'", runners.summarize("python", output, False))

    def test_node_keeps_the_failing_name_and_totals(self):
        output = "✔ adds\n✖ splits the bill (1ms)\n  AssertionError: share is wrong\n" + "x\n" * 20 + "ℹ fail 1\n"
        short = runners.summarize("node", output, False)
        self.assertIn("✖ splits the bill", short)
        self.assertIn("ℹ fail 1", short)

    def test_only_failures_are_shown(self):
        noise = "[INFO] downloading\n" * 500
        output = noise + "[ERROR] CartTest.total:12 expected 5 but was 4\n" + noise + "[INFO] BUILD FAILURE\n"
        short = runners.summarize("maven", output, False)
        self.assertIn("expected 5 but was 4", short)
        self.assertLess(len(short), 1000)


if __name__ == "__main__":
    unittest.main()
