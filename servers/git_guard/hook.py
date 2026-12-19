"""Git pre-push hook: stops the push if it would publish your identity or a secret.

Git runs it as `hook.py <remote> <url>` and lists what it is sending on stdin.
Any failure to check also stops the push. To skip once: git push --no-verify
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks  # noqa: E402


def main() -> int:
    try:
        findings = checks.Guard().push(Path.cwd(), sys.argv[1], sys.stdin.read().split("\n"))
    except Exception as exc:  # noqa: BLE001 - unchecked must never mean safe
        print(f"git-guard could not check this push, so it was stopped: {exc}", file=sys.stderr)
        return 1
    if not findings:
        print("git-guard: nothing private found.", file=sys.stderr)
        return 0
    print(f"git-guard stopped the push:\n{checks.report(findings)}\n"
          "Fix the commits, or if this is a false alarm add it to \"allow\" in servers/git_guard/config.json.",
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
