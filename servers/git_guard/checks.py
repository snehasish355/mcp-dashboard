"""The checks shared by the git-guard MCP tools and the Git pre-push hook.

Standard library only, so the hook stays fast and has nothing that can be missing.
Every match is masked in the report: it must not repeat the secret it found.
"""

from __future__ import annotations

import getpass
import json
import os
import re
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

BASE_DIR = Path(__file__).resolve().parent
ZERO = re.compile(r"0+")

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
NOT_A_DOMAIN = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")  # icon@2x.png is not an email
# Addresses that identify nobody.
PUBLIC_EMAILS = re.compile(
    r"(?i).+@users\.noreply\.github\.com|noreply@(?:github|anthropic)\.com|git@[\w.-]+|.+@example\.(?:com|org|net)")

SECRETS = [
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})"),
    ("AWS access key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("Google API key", r"\bAIza[0-9A-Za-z_-]{35}"),
    ("API key", r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}"),
    ("Notion token", r"\b(?:ntn_|secret_)[A-Za-z0-9]{40,}"),
    ("Slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("password or key written in the code",
     r"(?i)(?:password|passwd|api[_-]?key|client[_-]?secret|access[_-]?token)\w*[\"']?\s*[:=]\s*[\"'][^\"'\s$<{]{8,}[\"']"),
]
SECRETS = [(label, re.compile(pattern)) for label, pattern in SECRETS]

RISKY_NAMES = re.compile(r"(?i)(?:\.env(?:\.(?!example|sample|template)[\w-]+)?|.*\.(?:pem|pfx|p12|jks|keystore)|id_(?:rsa|ed25519|ecdsa))")
# Account names too common to mean anything.
COMMON_NAMES = {"user", "admin", "administrator", "owner", "test", "root", "runner", "default"}


class GitError(Exception):
    """Git could not answer, so nothing can be declared safe."""


@dataclass(frozen=True)
class Finding:
    where: str
    what: str
    shown: str = ""  # masked

    def __str__(self) -> str:
        return f"{self.where}: {self.what}" + (f" ({self.shown})" if self.shown else "")


def mask(value: str) -> str:
    if "@" in value:
        name, domain = value.split("@", 1)
        return f"{name[:1]}***@{domain}"
    return f"{value[:3]}***"


def git(repo: Path, *args: str, stdin: str | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotepath=off", *args], capture_output=True, input=stdin or "",
        encoding="utf-8", errors="replace", timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise GitError(result.stderr.strip()[:300] or f"git {args[0]} failed")
    return result.stdout


class Guard:
    def __init__(self, config: dict | None = None):
        if config is None:
            path = BASE_DIR / "config.json"
            # a broken config must stop the check: it may hold the words to look for
            config = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
        self.allowed_emails = {e.lower() for e in config.get("allowed_emails", [])}
        self.allow = [a for a in config.get("allow", []) if a]
        self.max_bytes = int(float(config.get("max_file_mb", 5)) * 1_000_000)
        terms = [("private word", t) for t in config.get("private_words", [])]
        for label, value in (("your Windows user name", getpass.getuser()), ("this PC's name", socket.gethostname())):
            if len(value) > 3 and value.lower() not in COMMON_NAMES:
                terms.append((label, value))
        # whole words only, so a public handle that starts with your first name is not a match
        self.terms = [(label, re.compile(rf"(?i)(?<![A-Za-z0-9]){re.escape(t.strip())}(?![A-Za-z0-9])"))
                      for label, t in terms if t.strip()]

    def email_ok(self, email: str) -> bool:
        return email.lower() in self.allowed_emails or bool(PUBLIC_EMAILS.fullmatch(email))

    def text(self, where: str, text: str) -> list[Finding]:
        """Identity and secrets in one line or block of text."""
        for allowed in self.allow:
            text = text.replace(allowed, "")
        found = [Finding(where, "email address", mask(m)) for m in EMAIL.findall(text)
                 if not self.email_ok(m) and not m.lower().endswith(NOT_A_DOMAIN)]
        for label, pattern in self.terms + SECRETS:
            match = pattern.search(text)
            if match:
                found.append(Finding(where, label, mask(match.group())))
        return found

    def filename(self, where: str, name: str) -> list[Finding]:
        found = self.text(where, name)
        if RISKY_NAMES.fullmatch(PurePosixPath(name).name):
            found.append(Finding(where, "a file that usually holds secrets"))
        return found

    def identity(self, where: str, role: str, name: str, email: str) -> list[Finding]:
        found = self.text(f"{where} {role} name", name)
        if not self.email_ok(email):
            found.append(Finding(where, f"{role} email is not a no-reply address", mask(email)))
        return found

    def patch(self, patch: str, prefix: str = "") -> list[Finding]:
        """The added lines of a unified diff."""
        found, name, number, in_header = [], "?", 0, True
        for line in patch.split("\n"):
            if line.startswith("diff --git "):
                in_header = True
            elif line.startswith("@@"):
                in_header = False
                match = re.search(r"\+(\d+)", line)
                number = int(match.group(1)) if match else 0
            elif in_header:
                if line.startswith("+++ "):
                    name = line[4:].strip().removeprefix("b/")
            elif line.startswith("+"):
                found += self.text(f"{prefix}{name}:{number}", line[1:])
                number += 1
        return found

    def commits(self, repo: Path, revisions: list[str]) -> list[Finding]:
        """Everything the commits selected by `revisions` would publish."""
        found: list[Finding] = []
        fields = git(repo, "log", "-z", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B", *revisions, "--").split("\0")
        for i in range(0, len(fields) - 5, 6):
            sha, author, author_email, committer, committer_email, message = fields[i:i + 6]
            where = f"commit {sha[:7]}"
            found += self.identity(where, "author", author, author_email)
            found += self.identity(where, "committer", committer, committer_email)
            found += self.text(f"{where} message", message)
        # every commit's own diff: a line removed in a later commit is still published
        log = git(repo, "log", "-p", "--text", "--unified=0", "--no-color", "--no-ext-diff", "--no-textconv",
                  "--diff-merges=first-parent", "--format=%x01%h", *revisions, "--")
        for block in log.split("\n\x01") if log else []:
            sha, _, patch = block.lstrip("\x01").partition("\n")
            found += self.patch(patch, f"commit {sha} ")
        objects = git(repo, "rev-list", "--objects", *revisions, "--")
        sizes = git(repo, "cat-file", "--batch-check=%(objecttype) %(objectsize) %(rest)", stdin=objects)
        for line in sizes.split("\n"):
            kind, _, rest = line.partition(" ")
            size, _, name = rest.partition(" ")
            if kind != "blob" or not name:
                continue
            found += self.filename(f"file {name}", name)
            if int(size) > self.max_bytes:
                found.append(Finding(f"file {name}", f"large file, {int(size) / 1_000_000:.1f} MB"))
        return found

    def pending(self, repo: Path) -> list[Finding]:
        """Changes not committed yet, and the identity the next commit would use."""
        found: list[Finding] = []
        for role in ("AUTHOR", "COMMITTER"):
            match = re.match(r"(.*) <(.*)> ", git(repo, "var", f"GIT_{role}_IDENT"))
            if match:
                found += self.identity("next commit", role.lower(), *match.groups())
        for extra in (["--cached"], []):  # staged, then not staged
            found += self.patch(git(repo, "diff", *extra, "--text", "--unified=0", "--no-color",
                                    "--no-ext-diff", "--no-textconv"), "uncommitted ")
        root = Path(git(repo, "rev-parse", "--show-toplevel").strip())
        changed = git(root, "diff", "--name-only", "-z", "--cached", "--diff-filter=d")
        untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z")
        for name in filter(None, changed.split("\0")):
            found += self.filename(f"file {name}", name)
        for name in filter(None, untracked.split("\0")):
            found += self.filename(f"new file {name}", name)
            path = root / name
            if not path.is_file():
                continue
            if path.stat().st_size > self.max_bytes:
                found.append(Finding(f"new file {name}", f"large file, {path.stat().st_size / 1_000_000:.1f} MB"))
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
                found += self.text(f"new file {name}:{number}", line)
        return found

    def push(self, repo: Path, remote: str, lines: list[str]) -> list[Finding]:
        """What Git is about to send, from the lines it gives the pre-push hook."""
        found: list[Finding] = []
        for line in lines:
            if not line.strip():
                continue
            _, local_sha, remote_ref, remote_sha = line.split()
            if ZERO.fullmatch(local_sha):
                continue  # deleting a branch sends nothing
            found += self.text("branch or tag name", remote_ref)
            if git(repo, "cat-file", "-t", local_sha).strip() == "tag":
                found += self.text(f"tag {remote_ref}", git(repo, "cat-file", "tag", local_sha))
            revisions = [local_sha, "--not", f"--remotes={remote}"]
            if not ZERO.fullmatch(remote_sha):
                try:
                    git(repo, "cat-file", "-e", remote_sha)
                    revisions.append(remote_sha)
                except GitError:
                    pass  # not fetched here: check more rather than less
            found += self.commits(repo, revisions)
        return found


def report(findings: list[Finding], limit: int = 30) -> str:
    unique = list(dict.fromkeys(findings))
    more = f"\n... and {len(unique) - limit} more" if len(unique) > limit else ""
    return "\n".join(f"- {f}" for f in unique[:limit]) + more


HOOK_MARK = "# git-guard pre-push"


def install_hook(repo: Path, python: str) -> str:
    """Add the pre-push hook to one repository. Never replaces a hook that is not ours."""
    folder = Path(git(repo, "rev-parse", "--git-path", "hooks").strip())
    folder = folder if folder.is_absolute() else repo / folder
    path = folder / "pre-push"
    if path.exists() and HOOK_MARK not in path.read_text(encoding="utf-8", errors="replace"):
        raise GitError(f"This repository already has its own pre-push hook ({path}). It was left alone.")
    folder.mkdir(parents=True, exist_ok=True)
    quote = lambda p: "'" + str(p).replace("\\", "/").replace("'", "'\\''") + "'"
    path.write_text(f'#!/bin/sh\n{HOOK_MARK}\nexec {quote(python)} {quote(BASE_DIR / "hook.py")} "$@"\n',
                    encoding="utf-8", newline="\n")
    os.chmod(path, 0o755)
    return str(path)
