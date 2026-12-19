"""git-guard: the checks and the real pre-push hook, in throwaway repositories.

Fake private values are joined from pieces so this file passes its own checks.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "servers" / "git_guard"))

import checks  # noqa: E402

SAFE = "1+someone@users.noreply.github.com"
PERSONAL = "someone@" + "gmail.com"
TOKEN = "ghp_" + "a" * 36


class GitGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "work"
        self.remote = Path(tmp.name) / "remote.git"
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
            self.env.pop(name, None)
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True, env=self.env)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True, env=self.env)
        self.git("config", "user.name", "someone")
        self.git("config", "user.email", SAFE)
        self.git("remote", "add", "origin", str(self.remote))
        self.guard = checks.Guard({"private_words": ["Zebulon"]})

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                              text=True, env=self.env)

    def commit(self, name: str, content: str, message: str = "change", *extra: str):
        (self.repo / name).write_text(content, encoding="utf-8")
        self.git("add", name)
        self.git("commit", "-q", "-m", message, *extra)

    def found(self) -> str:
        return checks.report(self.guard.commits(self.repo, ["HEAD"]))

    def test_clean_commit(self):
        self.commit("a.txt", "hello user@example.com\n")
        self.assertEqual(self.found(), "")

    def test_identity_and_secrets_are_found_and_masked(self):
        self.commit("a.txt", f"mail {PERSONAL}\ntoken {TOKEN}\nby Zebulon\n", "from Zebulon",
                    f"--author=someone <{PERSONAL}>")
        report = self.found()
        for expected in ("author email", "a.txt:1: email address", "a.txt:2: GitHub token",
                         "a.txt:3: private word", "message: private word"):
            self.assertIn(expected, report)
        self.assertNotIn(PERSONAL, report)
        self.assertNotIn(TOKEN, report)

    def test_line_removed_later_is_still_reported(self):
        self.commit("a.txt", f"{PERSONAL}\n")
        self.commit("a.txt", "removed\n")
        self.assertIn("email address", self.found())

    def test_handle_containing_a_private_word_is_allowed(self):
        self.assertEqual(self.guard.text("x", "zebulon355"), [])

    def test_risky_and_large_files(self):
        self.guard.max_bytes = 10
        self.commit(".env", "A=1\n")
        self.commit("big.txt", "x" * 50)
        report = self.found()
        self.assertIn("usually holds secrets", report)
        self.assertIn("large file", report)

    def test_uncommitted_and_untracked(self):
        self.commit("a.txt", "one\n")
        (self.repo / "a.txt").write_text(f"{PERSONAL}\n", encoding="utf-8")
        (self.repo / "new.txt").write_text("Zebulon\n", encoding="utf-8")
        report = checks.report(self.guard.pending(self.repo))
        self.assertIn("uncommitted a.txt:1", report)
        self.assertIn("new file new.txt:1", report)

    def test_hook_blocks_a_bad_push_and_passes_a_good_one(self):
        checks.install_hook(self.repo, sys.executable)
        self.commit("a.txt", "hello\n")
        self.git("push", "-q", "origin", "main")
        self.commit("b.txt", f"{PERSONAL}\n")
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.git("push", "origin", "main")
        self.assertIn("git-guard stopped the push", caught.exception.stderr)
        self.assertNotEqual(self.git("rev-parse", "HEAD").stdout, self.git("rev-parse", "origin/main").stdout)

    def test_hook_checks_an_annotated_tag(self):
        checks.install_hook(self.repo, sys.executable)
        self.commit("a.txt", "hello\n")
        self.git("push", "-q", "origin", "main")
        self.git("tag", "-a", "v1", "-m", f"by {PERSONAL}")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("push", "origin", "v1")

    def test_another_hook_is_not_replaced(self):
        hook = self.repo / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
        with self.assertRaises(checks.GitError):
            checks.install_hook(self.repo, sys.executable)
        self.assertIn("echo mine", hook.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
