"""docker, dev-servers and doc-reader, without Docker or Ollama."""

from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
TMP = Path(tempfile.mkdtemp(prefix="extra-servers-test-")).resolve()
(TMP / "work").mkdir()
os.environ["MCP_DASHBOARD_DATA"] = str(TMP / "data")
os.environ["ALLOWED_ROOTS"] = str(TMP / "work")


def load(folder: str):
    spec = importlib.util.spec_from_file_location(f"{folder}_server", REPO_ROOT / "servers" / folder / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


docker, dev, docs = load("docker"), load("dev_servers"), load("doc_reader")
WORK = TMP / "work"


class Docker(unittest.TestCase):
    def test_only_errors_and_secrets_hidden(self):
        log = "started\nERROR db password=hunter2 refused\nok\nfailed: postgres://me:pw123@db/x\n"
        out = docker.filter_errors(log, 10)
        self.assertIn("2 error or warning lines", out)
        self.assertNotIn("hunter2", out)
        self.assertNotIn("pw123", out)
        self.assertNotIn("started", out)

    def test_name_cannot_be_an_option(self):
        with mock.patch.object(docker, "_docker") as run:
            self.assertIn("Give a container name", docker.restart_container("--all"))
            run.assert_not_called()

    def test_daemon_off(self):
        failed = subprocess.CompletedProcess([], 1, "", "failed to connect to the docker API at npipe")
        with mock.patch.object(docker.shutil, "which", return_value="docker"), \
                mock.patch.object(docker.subprocess, "run", return_value=failed):
            self.assertIn("Docker is not running", docker.list_containers())


class DevServers(unittest.TestCase):
    def test_only_own_dev_programs_may_be_stopped(self):
        inside, outside = str(WORK / "app"), str(TMP / "other")
        self.assertTrue(dev.may_stop("node.exe", ["node"], inside))
        self.assertFalse(dev.may_stop("node.exe", ["node"], outside))
        self.assertFalse(dev.may_stop("postgres.exe", ["postgres"], inside))
        with mock.patch.object(dev, "ALLOWED_ROOTS", [REPO_ROOT.parent]):
            self.assertFalse(dev.may_stop("python.exe", ["python", str(REPO_ROOT / "dashboard" / "app.py")], ""))

    def test_port_is_listed_and_stopped(self):
        code = "import socket,time;s=socket.socket();s.bind(('127.0.0.1',0));s.listen();" \
               "print(s.getsockname()[1],flush=True);time.sleep(60)"
        child = subprocess.Popen([sys.executable, "-c", code], cwd=WORK, stdout=subprocess.PIPE, text=True)
        try:
            port = int(child.stdout.readline())
            self.assertIn(f"port {port}", dev.list_ports(port))
            self.assertIn("Stopped", dev.stop_server(port=port))
            child.wait(timeout=10)
        finally:
            child.kill()
            child.stdout.close()

    def test_start_errors_and_stop(self):
        if not dev.shutil.which("npm"):
            self.skipTest("npm is not installed")
        app = WORK / "app"
        app.mkdir(exist_ok=True)
        (app / "server.js").write_text(
            "console.log('Error: sample');require('http').createServer().listen(0)", encoding="utf-8")
        (app / "package.json").write_text('{"scripts":{"dev":"node server.js"}}', encoding="utf-8")
        try:
            self.assertIn("port", dev.start_server(str(app)))
            self.assertIn("already running", dev.start_server(str(app)))
            self.assertIn("Error: sample", dev.server_errors(str(app)))
        finally:
            self.assertIn("Stopped", dev.stop_server(str(app)))

    def test_unknown_script_and_outside_folder(self):
        self.assertIn("Access denied", dev.start_server(str(TMP)))
        (WORK / "package.json").write_text('{"scripts":{"deploy":"x"}}', encoding="utf-8")
        self.assertIn("Choose a script", dev.start_server(str(WORK), "deploy"))


class DocReader(unittest.TestCase):
    def test_word_in_parts(self):
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        body = "".join(f"<w:p><w:r><w:t>line {i}</w:t></w:r></w:p>" for i in range(100))
        with zipfile.ZipFile(WORK / "a.docx", "w") as z:
            z.writestr("word/document.xml", f"<w:document xmlns:w='{ns}'><w:body>{body}</w:body></w:document>")
        first = docs.read_document(str(WORK / "a.docx"), max_chars=200)
        self.assertIn("line 0", first)
        self.assertIn("Continue with start=200", first)

    def test_outside_and_unknown_files(self):
        (TMP / "secret.pdf").write_bytes(b"x")
        (WORK / "a.txt").write_text("x", encoding="utf-8")
        self.assertIn("Access denied", docs.read_document(str(TMP / "secret.pdf")))
        self.assertIn("Access denied", docs.read_document(str(WORK / ".." / "secret.pdf")))
        self.assertIn("Only PDF", docs.read_document(str(WORK / "a.txt")))

    @unittest.skipUnless(os.name == "nt", "Windows OCR")
    def test_image_text(self):
        image = WORK / "words.png"
        draw = ("Add-Type -AssemblyName System.Drawing;$b=New-Object Drawing.Bitmap 600,150;"
                "$g=[Drawing.Graphics]::FromImage($b);$g.Clear('White');"
                "$g.DrawString('HELLO READER',(New-Object Drawing.Font 'Arial',40),[Drawing.Brushes]::Black,10,30);"
                f"$b.Save('{image}')")
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", draw], check=True)
        self.assertIn("HELLO", docs.read_document(str(image)).upper())


if __name__ == "__main__":
    unittest.main()
