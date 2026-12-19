# ollama-local

An MCP server that lets Claude use your local Ollama models as tools, so large files and
logs can be handled on your PC and Claude only gets a short answer.

| Tool | What it does |
|---|---|
| `ask_local(prompt, system="")` | Sends a prompt to `qwen2.5-coder:3b` |
| `summarize_file(path, max_words=150)` | Summarizes a text or code file |
| `ask_file(path, question)` | Answers a question about one file |
| `summarize_folder(path)` | One line per file, up to 30 files |
| `analyze_log(path, question="")` | Finds and explains the errors in a log |
| `commit_message(repo_path)` | Drafts a commit message from the git diff (commits nothing) |
| `index_folder(path, extensions=[...])` | Builds a search index of a folder (by default `.py`, `.java`, `.kt`, `.md`, `.txt`) |
| `search_index(query, top_k=5, full=False)` | Finds the closest matches: file, score and a short snippet |

Setup and registration are in the [main README](../../README.md).

## Saving Claude tokens

Tokens are saved only when a large file or log stays on your PC and Claude gets a short
answer. So give these tools a **path**. Pasting text into `ask_local` saves nothing.
Copy [docs/CLAUDE.example.md](../../docs/CLAUDE.example.md) to `CLAUDE.md` in the folder you
work in, to tell Claude Code to prefer these tools there.

## Choose which folders may be read

Nothing can be read until you allow a folder. Use **one** of these:

- **Environment variable** `ALLOWED_ROOTS`, with folders separated by `;`
  (used in the registration commands in the main README).
- **Config file**: in this folder, copy `config.example.json` to `config.json` and edit it.
  In JSON, every `\` must be written `\\`. `config.json` is never uploaded to Git.

If `ALLOWED_ROOTS` is set, `config.json` is ignored. Restart the server after changing either.

## Settings

All are optional Windows environment variables.

| Variable | Default | What it changes |
|---|---|---|
| `ALLOWED_ROOTS` | none | Folders the tools may read, separated by `;` |
| `OLLAMA_URL` | `http://localhost:11434` | Where Ollama runs |
| `OLLAMA_CHAT_MODEL` | `qwen2.5-coder:3b` | The model that writes answers |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | The model used for the search index |
| `OLLAMA_MCP_DB` | `data\ollama-local\index.db` | Where the search index is kept |

## Test

Ollama must be running. From the project folder:

```powershell
.\.venv\Scripts\python tests\smoke_ollama_local.py
```

It starts the server, calls every tool on a temporary sample folder, and checks the
blocked-path, paused and "Ollama not running" cases. It takes a few minutes. Read the
output against this list:

| Step | Expected result |
|---|---|
| chat | A short answer such as `blue` |
| summary | Mentions `add` and `compound_interest` |
| long file | Ends with a note that only the start and end were summarized |
| first index | 3 files indexed (`node_modules` skipped) |
| re-index | 0 indexed, 3 unchanged |
| search | `calc.py` ranks first |
| BLOCKED (several steps) | `Access denied` |
| one changed, one deleted | 1 indexed, 1 unchanged, 1 removed |
| ollama down | `Ollama is not running. Start it first.` |
| paused | `The ollama-local tools are paused from the dashboard...` |

It uses a temporary data folder, so your real dashboard numbers are not changed.

### By hand, inside Claude

1. "Use ask_local to explain what a Python list comprehension is."
2. "Use summarize_file on C:\Projects\mcp-dashboard\servers\ollama_local\server.py."
3. "Use index_folder on C:\Projects\mcp-dashboard."
4. "Use search_index for: how are paths checked for safety?"
5. "Use summarize_file on C:\Windows\win.ini." (should be refused)

## Good to know

- **Read-only:** your files are only read. The server writes only to
  `data\ollama-local\` (search index and log) and `data\usage.db` (token counts only).
- **The index holds copies of your file text** in `data\ollama-local\index.db`. Delete that
  file to clear it.
- **Secrets:** anything inside an allowed folder can be read, and tool results go back to
  Claude, which is a cloud service. "Local model" does not mean the text stays on your PC.
  Do not allow folders containing passwords or keys.
- **Memory:** there is one chat model, unloaded 2 minutes after use. The small embedding
  model can be loaded at the same time (about 2.6 GB of GPU memory together).
  To force one model at a time, set the Windows environment variable
  `OLLAMA_MAX_LOADED_MODELS=1` and restart Ollama. Switching models then gets slower.
- **Big folders:** the first index can take a while, and Claude may stop waiting.
  Index smaller subfolders; files already finished are kept.
- Files over 1 MB and binary files are not indexed.
- Errors are written to `data\ollama-local\server.log`.
