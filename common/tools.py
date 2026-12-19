"""A decorator that gives every tool the same behaviour.

    from common.tools import ToolError, make_tool

    tool = make_tool("my-server", log)

    @mcp.tool()
    @tool
    def my_tool(path: str) -> str:
        ...

It refuses work while the server is paused, turns ToolError into a short message
for Claude, logs unexpected errors, and records the call for the dashboard.
"""

from __future__ import annotations

import functools
import logging
from typing import Callable

from . import pause, usage


class ToolError(Exception):
    """An error whose message is safe and useful to show to the user."""


def make_tool(server: str, log: logging.Logger) -> Callable:
    def decorate(fn: Callable[..., str]) -> Callable[..., str]:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs) -> str:
            if pause.is_paused(server):
                return (f"The {server} tools are paused from the dashboard. Do the task without them, "
                        "or ask the user to press Resume on the dashboard's MCP servers tab.")
            usage.start()
            try:
                result = fn(*args, **kwargs)
            except ToolError as exc:
                usage.discard_source()
                result = str(exc)
            except Exception:  # noqa: BLE001
                log.exception("Unexpected error in %s", fn.__name__)
                usage.discard_source()
                result = f"Unexpected error in {fn.__name__}. See the server log for details."
            usage.save(server, fn.__name__, len(result))
            return result
        return wrapper
    return decorate
