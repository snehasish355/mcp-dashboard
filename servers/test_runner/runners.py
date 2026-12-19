"""How each kind of project is recognised, what command runs its tests, and which
lines of the output are worth showing. No MCP code here, so it is easy to test."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

SKIP_DIRS = {"node_modules", ".git", "build", "target", "dist", ".gradle", "venv", ".venv", "__pycache__",
             ".next", ".expo", ".idea", "data"}
KINDS = ("maven", "gradle", "node", "python")
MAX_REPLY = 6_000


class Missing(Exception):
    """A tool that is needed is not installed."""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _test_script(folder: Path) -> str:
    try:
        script = json.loads(_read(folder / "package.json")).get("scripts", {}).get("test", "")
    except (ValueError, AttributeError):
        return ""
    return "" if "no test specified" in script else script


def kinds(folder: Path) -> list[str]:
    """Which kinds of tests this folder itself holds."""
    has = {
        "maven": (folder / "pom.xml").is_file(),
        "gradle": any((folder / n).is_file() for n in
                      ("settings.gradle", "settings.gradle.kts", "build.gradle", "build.gradle.kts")),
        "node": bool(_test_script(folder)),
        "python": any((folder / n).is_file() for n in ("pytest.ini", "pyproject.toml", "setup.py", "tox.ini"))
        or any(folder.glob("test_*.py")) or any(folder.glob("tests/test_*.py")),
    }
    return [k for k in KINDS if has[k]]


def find_projects(root: Path, depth: int = 3) -> list[tuple[Path, list[str]]]:
    """Projects at or below root. A project's own subfolders are not listed again."""
    found = kinds(root)
    if found:
        return [(root, found)]
    if depth <= 0:
        return []
    projects = []
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and p.name not in SKIP_DIRS
                         and not p.is_symlink())
    except OSError:
        return []
    for folder in folders:
        projects += find_projects(folder, depth - 1)
    return projects


def is_android(folder: Path) -> bool:
    files = [*folder.glob("build.gradle*"), *folder.glob("*/build.gradle*")]
    return any(re.search(r"com\.android|libs\.plugins\.android|androidApplication", _read(f)) for f in files)


def _program(name: str, help_text: str) -> str:
    path = shutil.which(name)
    if not path:
        raise Missing(f"'{name}' is not installed or not on PATH. {help_text}")
    return path


def command(folder: Path, kind: str, only: str = "") -> list[str]:
    """The fixed command for this kind of project. `only` narrows it to some tests."""
    windows = os.name == "nt"
    if kind == "maven":
        wrapper = folder / ("mvnw.cmd" if windows else "mvnw")
        run = str(wrapper) if wrapper.is_file() else _program("mvn", "Install Maven or add the Maven wrapper.")
        return [run, "-B", "test"] + ([f"-Dtest={only}"] if only else [])
    if kind == "gradle":
        wrapper = folder / ("gradlew.bat" if windows else "gradlew")
        run = str(wrapper) if wrapper.is_file() else _program("gradle", "Add the Gradle wrapper to the project.")
        task = "testDebugUnitTest" if is_android(folder) else "test"
        return [run, task, "--console=plain"] + (["--tests", only] if only else [])
    if kind == "node":
        run = _program("npm", "Install Node.js from https://nodejs.org.")
        return [run, "test", "--silent"] + (["--", only] if only else [])
    # python: the project's own environment first
    venvs = [folder / v / ("Scripts/python.exe" if windows else "bin/python") for v in (".venv", "venv")]
    python = next((str(v) for v in venvs if v.is_file()), "") or _program("python", "Install Python.")
    if subprocess.run([python, "-c", "import pytest"], capture_output=True, stdin=subprocess.DEVNULL,
                      timeout=60).returncode == 0:
        return [python, "-m", "pytest", "-q", "--tb=short", "-rfE"] + (["-k", only] if only else [])
    start = "tests" if (folder / "tests").is_dir() else "."
    return [python, "-m", "unittest", "discover", "-s", start] + (["-k", only] if only else [])


def java_home() -> str:
    """Maven and Gradle wrappers need JAVA_HOME. Find one if it is not set."""
    if os.environ.get("JAVA_HOME"):
        return os.environ["JAVA_HOME"]
    java = shutil.which("java")
    if java:
        try:
            out = subprocess.run([java, "-XshowSettings:properties", "-version"], capture_output=True,
                                 text=True, stdin=subprocess.DEVNULL, timeout=30).stderr
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        found = re.search(r"java\.home = (.+)", out)
        if found:
            return found.group(1).strip()
    studio = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Android" / "Android Studio" / "jbr"
    return str(studio) if studio.is_dir() else ""


# kind -> (a line that starts something worth showing, how many lines after it to keep)
INTERESTING = {
    "python": (r"^(E\s|FAILED |ERROR[ :]|FAIL: |Traceback )|^=+ (FAILURES|ERRORS)|^[\w.]*(Error|Exception)\b", 6),
    "maven": (r"^\[ERROR\]|BUILD FAILURE|<<< (FAILURE|ERROR)", 3),
    "gradle": (r" FAILED$|^e: |: error:|^\* What went wrong|BUILD FAILED", 4),
    "node": (r"●|✕|✗|✖|^\s*FAIL |Error:|AssertionError", 8),
}
SUMMARY = re.compile(r"Tests run:|^Ran \d+ test|^OK\b|^FAILED \(|\d+ (passed|failed)|BUILD (SUCCESS|FAIL)"
                     r"|^\s*(Tests|Test Suites|Test Files):|tests? completed|^ℹ (tests|pass|fail) ")


def summarize(kind: str, output: str, passed: bool) -> str:
    """The failures and totals of a test run, without the noise."""
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", ln)[:300] for ln in output.splitlines()]
    totals = [ln for ln in lines if SUMMARY.search(ln)][-6:]
    if passed:
        return "\n".join(totals) or "\n".join(lines[-3:])
    pattern, after = INTERESTING[kind]
    wanted: set[int] = set()
    for i, line in enumerate(lines):
        if re.search(pattern, line):
            wanted.update(range(i, min(len(lines), i + after + 1)))
    if not wanted:  # an unknown kind of failure: the end of the output usually says why
        return "\n".join(lines[-40:])[-MAX_REPLY:]
    text = "\n".join(lines[i] for i in sorted(wanted))
    if len(text) > MAX_REPLY:  # the first failures are usually the cause
        text = text[:MAX_REPLY] + "\n[... more failures left out ...]"
    tail = [ln for ln in totals if ln not in text]
    return text + ("\n\n" + "\n".join(tail) if tail else "")
