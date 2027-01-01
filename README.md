# mcp-dashboard

Local MCP servers for Claude, plus a dashboard that shows how many Claude tokens you used
and how many your local models saved.

| Server | What it does |
|---|---|
| [ollama-local](servers/ollama_local/README.md) | Lets Claude use your local Ollama models to summarize files, answer questions about them, explain logs, draft commit messages and search a folder |
| [test-runner](servers/test_runner/README.md) | Runs Java, Kotlin, Android, Python and JavaScript/TypeScript tests and gives Claude only the failures |
| [notion-lock](servers/notion_lock/README.md) | Locks and unlocks Notion pages when you ask |
| [git-guard](servers/git_guard/README.md) | Stops a push that would publish your email, name or a secret |
| [docker](servers/docker/README.md) | Shows containers and only the errors from their logs |
| [dev-servers](servers/dev_servers/README.md) | Shows what is using which port, and starts or stops your apps |
| [doc-reader](servers/doc_reader/README.md) | Reads PDFs, Word files and images on your PC |

Built for Windows 11 and PowerShell.

## What is in this project

| Folder | What it holds |
|---|---|
| `servers\` | One folder per MCP server |
| `dashboard\` | The token dashboard web page (one file per tab in `dashboard\tabs\`) |
| `common\` | Code the servers share: pause, usage counting, starting the dashboard |
| `tests\` | Automatic tests |
| `docs\` | Guides, and an example `CLAUDE.md` |
| `data\` | Created when you run it: usage numbers, search index, logs. **Never uploaded to Git.** |

## Where and how to run the commands

There are two places to type things:

- **PowerShell**: for the commands in the grey `powershell` boxes.
- **The Claude chat box**: for plain-English requests such as "Use ask_local to ...".
  These do not work in PowerShell.

To open PowerShell, do **one** of these:

- In VS Code, press ``Ctrl+` `` (the key above Tab) to open the terminal.
- In Windows, press the Start key, type `PowerShell`, and press Enter.

Then paste one line at a time, press Enter, and wait until the prompt comes back.

| What you want to do | Where | Which folder | Command |
|---|---|---|---|
| Install (first time only) | PowerShell | `mcp-dashboard` | see [Setup](#setup) |
| Check Ollama and its models | PowerShell | any | `ollama list` |
| Connect to Claude Code (once) | PowerShell | any | see [Register with Claude Code](#register-with-claude-code) |
| Check the connection | PowerShell | any | `claude mcp list` |
| Open the dashboard | PowerShell | `mcp-dashboard` | `.\.venv\Scripts\python -m dashboard` |
| Run the automatic tests | PowerShell | `mcp-dashboard` | see [Tests](#tests) |
| Use the tools | Claude chat | any | "Use ask_local to explain ..." |

The examples use `C:\Projects\mcp-dashboard` as the project folder. Use your own. To go there:

```powershell
cd C:\Projects\mcp-dashboard
```

You do not need to start a server yourself. Claude starts it when it needs it.

## Setup

You need [Python](https://www.python.org/downloads/) 3.10 or newer, and
[Ollama](https://ollama.com/) installed and running.

```powershell
git clone https://github.com/snehasish355/mcp-dashboard.git C:\Projects\mcp-dashboard
cd C:\Projects\mcp-dashboard
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
ollama pull qwen2.5-coder:3b
ollama pull nomic-embed-text
```

You do not need to "activate" the venv, because every command calls its Python directly.

Then choose which folders `ollama-local` may read. Nothing can be read until you do. The
commands below use `ALLOWED_ROOTS=C:\Projects`; change it to your own folders, separated by
`;`. Other ways are in the [ollama-local README](servers/ollama_local/README.md#choose-which-folders-may-be-read).

## Register with Claude Code

```powershell
claude mcp add ollama-local --scope user --env "ALLOWED_ROOTS=C:\Projects" -- C:\Projects\mcp-dashboard\.venv\Scripts\python.exe C:\Projects\mcp-dashboard\servers\ollama_local\server.py
```

Check it with `claude mcp list`, then start a new Claude Code session.
To remove it: `claude mcp remove ollama-local --scope user`.

## Register with Claude Desktop

Open **Settings > Developer > Edit Config**. This opens `claude_desktop_config.json`.
Add the entry below. If the file already has `mcpServers`, add only the `ollama-local`
entry inside it.

```json
{
  "mcpServers": {
    "ollama-local": {
      "command": "C:\\Projects\\mcp-dashboard\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Projects\\mcp-dashboard\\servers\\ollama_local\\server.py"],
      "env": {
        "ALLOWED_ROOTS": "C:\\Projects"
      }
    }
  }
}
```

In JSON, every `\` must be written `\\`. Quit Claude Desktop completely (from the system
tray) and open it again.

## Token dashboard

```powershell
cd C:\Projects\mcp-dashboard
.\.venv\Scripts\python -m dashboard
```

Then open <http://localhost:8765> in your browser. Press `Ctrl+C` in PowerShell to stop it.

**It also starts by itself.** When Claude Desktop or Claude Code (VS Code, IntelliJ) starts
one of these servers, the server starts the dashboard in the background and opens your
browser, unless it is already running. To close it, use **Close this dashboard** on the
**MCP servers** tab.

| Tab | What it shows |
|---|---|
| Daily | A bar for each day: Claude tokens and local tokens. **Today** has a bar for each hour |
| Models | Usage for each Claude model and each local model |
| Savings | What a cheaper Claude model, or more use of the local model, could have saved |
| Local tools | Calls to each local tool, with its server and model |
| MCP servers | Each MCP server and its status. Pause or resume this project's servers, stop running servers, start or stop Ollama |
| About | How the numbers are worked out, and their limits |

There is no Start button for a server, because Claude starts it itself when it needs it.

Each open connection shows the app that made it, when, and its process number; Claude Code
connections also show the project folder and chat name. The button at the top right chooses
light or dark and one of five color themes.

Claude tokens come from Claude Code's own records in `%USERPROFILE%\.claude\projects`.
Claude Desktop and claude.ai chats are not included. The dashboard can be opened only from
this PC.

### Dashboard settings

All are optional Windows environment variables. Restart Claude after changing one.

| Variable | Default | What it changes |
|---|---|---|
| `MCP_DASHBOARD_AUTOSTART` | `1` | Set to `0` so servers do not start the dashboard |
| `DASHBOARD_PORT` | `8765` | The port of the web page |
| `CLAUDE_SUBSCRIPTION_DATE` | recorded by Claude Code | The day your subscription began (`YYYY-MM-DD`), for the **Since renewal** range |
| `MCP_DASHBOARD_DATA` | `data` in the project | Where usage numbers, indexes and logs are kept |
| `CLAUDE_PROJECTS_DIR` | `%USERPROFILE%\.claude\projects` | Where Claude Code's records are read from |
| `MCP_DASHBOARD_PRICE_UPDATE` | `1` | Set to `0` so model prices are not updated from the internet |

### Model names and prices

They are in [dashboard/models.properties](dashboard/models.properties), one line per model.
The dashboard updates that file from
[Anthropic's pricing page](https://platform.claude.com/docs/en/about-claude/pricing) once a day,
and within the hour when it sees a model with no price, so a new model needs no code change.
This is the dashboard's only request to the internet, and it sends nothing about you. The
**About** tab says when it last worked.

## Tests

From the project folder. The dashboard and shared code (no Ollama needed, about 15 seconds):

```powershell
.\.venv\Scripts\python tests\test_dashboard.py
```

It should end with `OK`.

The `test-runner` server (no extra software needed):

```powershell
.\.venv\Scripts\python tests\test_test_runner.py
```

The `notion-lock` server (Notion is not contacted):

```powershell
.\.venv\Scripts\python tests\test_notion_lock.py
```

The `git-guard` server (needs only Git):

```powershell
.\.venv\Scripts\python tests\test_git_guard.py
```

The `docker`, `dev-servers` and `doc-reader` servers (no Docker or Ollama needed):

```powershell
.\.venv\Scripts\python tests\test_extra_servers.py
```

The `ollama-local` server (Ollama must be running, a few minutes):

```powershell
.\.venv\Scripts\python tests\smoke_ollama_local.py
```

The [ollama-local README](servers/ollama_local/README.md#test) lists what each step should show.
The tests use a temporary data folder, so your real numbers are not changed.

## Add a new MCP server

See [docs/adding-a-server.md](docs/adding-a-server.md). A new server that uses the shared code
shows up on the dashboard by itself, with a working Pause button and its own usage numbers.

## Your data

- Everything the project writes goes in the `data\` folder:
  - `data\usage.db` holds token counts only, no text;
  - `data\ollama-local\` holds the search index (which has copies of your file text) and
    the log.
- `.gitignore` keeps `data\`, logs, databases, `config.json`, `.env` and `.venv` out of
  Git, so they are never uploaded.
- Tool results go back to Claude, which is a cloud service. "Local model" does not mean the
  text stays on your PC. Do not allow folders that contain passwords or keys.

## Good to know

- `mcp` is pinned below 2.0 because 2.x renamed `FastMCP`.
- Costs use list prices per million tokens, so check them against your plan.
- Until a new model is on the pricing page, the cost card names it as left out. A price change
  applies to past days too, because costs are worked out when the page is drawn.

## License

[MIT](LICENSE)
