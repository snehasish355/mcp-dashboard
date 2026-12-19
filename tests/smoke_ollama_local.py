"""Smoke test: starts server.py over stdio and calls every tool once.

Usage (from the project folder):  .venv\\Scripts\\python tests\\smoke_ollama_local.py
It creates a small sample folder and a throw-away index in your temp folder, so
your real data folder is not touched.
"""

import asyncio
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().parents[1] / "servers" / "ollama_local" / "server.py"


async def run(env: dict, calls: list[tuple[str, str, dict]]) -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=env)
    async with stdio_client(params, errlog=open(os.devnull, "w")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("Tools:", ", ".join(t.name for t in tools.tools))
            for label, name, args in calls:
                result = await session.call_tool(name, args)
                text = "\n".join(c.text for c in result.content if c.type == "text")
                print(f"\n=== {label}: {name} ===\n{text[:700]}")


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "sample"
        (root / "node_modules").mkdir(parents=True)
        (root / "calc.py").write_text(
            "def add(a, b):\n    return a + b\n\n\ndef compound_interest(p, rate, years):\n"
            "    return p * (1 + rate) ** years\n", encoding="utf-8")
        (root / "notes.md").write_text(
            "# Garden notes\nWater the tomatoes every morning and prune the basil weekly.\n",
            encoding="utf-8")
        (root / "long.txt").write_text("This line is filler about nothing.\n" * 600, encoding="utf-8")
        (root / "node_modules" / "skip.py").write_text("x = 1\n", encoding="utf-8")
        (Path(tmp) / "secret.txt").write_text("outside the allowed root", encoding="utf-8")

        data = Path(tmp) / "data"
        env = dict(os.environ, ALLOWED_ROOTS=str(root), MCP_DASHBOARD_DATA=str(data),
                   MCP_DASHBOARD_AUTOSTART="0")

        (root / "build.log").write_text(
            "compiling...\n" * 300 + "ERROR: cannot find symbol 'totalPrice' in Cart.java line 42\n"
            "BUILD FAILED\n", encoding="utf-8")
        repo = root / "repo"
        repo.mkdir()
        (repo / "greet.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "greet.py"], check=True)

        await run(env, [
            ("chat", "ask_local", {"prompt": "Reply with one word: what colour is a clear daytime sky?"}),
            ("summary", "summarize_file", {"path": str(root / "calc.py"), "max_words": 60}),
            ("long file", "summarize_file", {"path": str(root / "long.txt"), "max_words": 40}),
            ("first index", "index_folder", {"path": str(root)}),
            ("re-index, nothing changed", "index_folder", {"path": str(root)}),
            ("search", "search_index", {"query": "money growing over several years", "top_k": 2}),
            ("ask file", "ask_file", {"path": str(root / "calc.py"), "question": "What does add do?"}),
            ("folder", "summarize_folder", {"path": str(root)}),
            ("log", "analyze_log", {"path": str(root / "build.log")}),
            ("commit", "commit_message", {"repo_path": str(repo)}),
            ("BLOCKED ask_file", "ask_file", {"path": str(Path(tmp) / "secret.txt"), "question": "?"}),
            ("BLOCKED folder", "summarize_folder", {"path": str(tmp)}),
            ("BLOCKED log", "analyze_log", {"path": str(Path(tmp) / "secret.txt")}),
            ("BLOCKED commit", "commit_message", {"repo_path": str(tmp)}),
            ("BLOCKED outside root", "summarize_file", {"path": str(Path(tmp) / "secret.txt")}),
            ("BLOCKED traversal", "summarize_file", {"path": str(root) + "\\..\\secret.txt"}),
            ("BLOCKED index parent", "index_folder", {"path": str(root / "..")}),
        ])

        (root / "notes.md").write_text("# Garden notes\nNow also feed the roses.\n", encoding="utf-8")
        (root / "calc.py").unlink()
        await run(env, [("one changed, one deleted", "index_folder", {"path": str(root)})])

        print("\n##### Simulating Ollama not running #####")
        await run(dict(env, OLLAMA_URL="http://127.0.0.1:1"), [
            ("ollama down", "ask_local", {"prompt": "hi"}),
            ("ollama down", "search_index", {"query": "roses"}),
        ])

        print("\n##### Paused from the dashboard #####")
        (data / "paused").mkdir(exist_ok=True)
        (data / "paused" / "ollama-local").write_text("test", encoding="utf-8")
        await run(env, [("paused", "ask_local", {"prompt": "hi"})])

        print("\n##### Recorded usage (server, tool, model, prompt, output, file chars, reply chars) #####")
        con = sqlite3.connect(data / "usage.db")
        for row in con.execute(
            "SELECT server, tool, model, prompt_tokens, output_tokens, source_chars, returned_chars FROM usage"
        ):
            print(row)
        con.close()


if __name__ == "__main__":
    asyncio.run(main())
