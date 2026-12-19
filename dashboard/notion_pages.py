"""Lock or unlock every Notion page shared with the notion-lock integration.

Notion is asked in a background thread, so the dashboard page never waits long.
The secret stays inside the notion-lock server code and is never shown.
"""

from __future__ import annotations

import functools
import importlib.util
import logging
import threading
import time

from common import pause
from common.paths import REPO_ROOT

SERVER_NAME = "notion-lock"
CACHE_SECONDS = 60
FIRST_WAIT = 5.0  # how long the first page load waits for Notion
log = logging.getLogger(SERVER_NAME)

_guard = threading.Lock()
_checker: threading.Thread | None = None
_state = {"total": None, "unlocked": 0, "checked": 0.0, "error": "",
          "job": "", "done": 0, "todo": 0, "result": ""}


@functools.cache
def _server():
    # loaded by path under its own name: other servers also have a server.py
    spec = importlib.util.spec_from_file_location(
        "notion_lock_server", REPO_ROOT / "servers" / "notion_lock" / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def search_pages() -> list[tuple[str, bool]]:
    """(id, is locked) for every page shared with the integration."""
    server = _server()
    pages: list[tuple[str, bool]] = []
    body = {"page_size": 100, "filter": {"property": "object", "value": "page"}}
    while True:
        data = server.request("POST", server.BASE + "search", body)
        pages += [(p["id"], bool(p.get("is_locked"))) for p in data.get("results", [])]
        if not data.get("has_more"):
            return pages
        body = {**body, "start_cursor": data["next_cursor"]}


def _explain(exc: Exception) -> str:
    if isinstance(exc, _server().ToolError):
        return str(exc)
    log.exception("Notion request failed")
    return "Something went wrong. See the notion-lock server log."


def _check() -> None:
    try:
        pages = search_pages()
        update = {"total": len(pages), "unlocked": sum(not locked for _, locked in pages), "error": ""}
    except Exception as exc:  # noqa: BLE001
        update = {"error": _explain(exc)}
    with _guard:
        if not _state["job"]:  # a running job knows better
            _state.update(update, checked=time.monotonic())


def status() -> dict:
    """What is known now. Starts a new check when the last one is old."""
    global _checker
    with _guard:
        stale = not _state["checked"] or time.monotonic() - _state["checked"] > CACHE_SECONDS
        if stale and not _state["job"] and not (_checker and _checker.is_alive()):
            _checker = threading.Thread(target=_check, daemon=True)
            _checker.start()
        checker, first = _checker, not _state["checked"]
    if first and checker:
        checker.join(FIRST_WAIT)
    with _guard:
        return dict(_state)


def _run(lock: bool) -> None:
    word = "Locked" if lock else "Unlocked"
    update: dict = {}
    try:
        pages = search_pages()
        todo = [page for page, locked in pages if locked is not lock]
        with _guard:
            _state.update(todo=len(todo))
        failed, why = 0, ""
        for page in todo:
            try:
                _server().set_lock(page, lock)
            except Exception as exc:  # noqa: BLE001 - one page must not stop the rest
                failed, why = failed + 1, _explain(exc)
            with _guard:
                _state["done"] += 1
        changed = len(todo) - failed
        result = f"{word} {changed} of {len(todo)} pages."
        if failed:
            result += f" {failed} failed. Last problem: {why}"
        left = failed if lock else len(pages) - failed
        update = {"total": len(pages), "unlocked": left, "result": result, "error": ""}
    except Exception as exc:  # noqa: BLE001
        update = {"error": _explain(exc)}
    finally:
        with _guard:
            _state.update(update, job="", checked=time.monotonic())


def start(lock: bool) -> str:
    """Lock or unlock everything, in the background. Returns a message for the page."""
    if pause.is_paused(SERVER_NAME):
        return "notion-lock is paused. Press Resume first."
    with _guard:
        if _state["job"]:
            return "Notion pages are already being changed. Please wait."
        _state.update(job="Locking" if lock else "Unlocking", done=0, todo=0, result="")
    threading.Thread(target=_run, args=(lock,), daemon=True).start()
    return f"{'Locking' if lock else 'Unlocking'} all Notion pages. Progress is shown below."
