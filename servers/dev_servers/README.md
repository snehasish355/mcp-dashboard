# dev-servers

What is using which port, and start or stop your apps.

| Tool | What it does |
|---|---|
| `list_ports` | Programs listening on ports, and their folders |
| `start_server` | Runs a `package.json` script (`dev`, `start`, `serve`, `preview`) in the background |
| `server_errors` | Recent errors from a server started here |
| `stop_server` | Stops it, or the development program on a port |

Only npm, pnpm and yarn projects can be started. Stopping by port works only for programs such as
Node, Python or Java that run from an allowed folder, never for the dashboard or these servers.
Starting a server runs that project's code.

Allowed folders come from the `ALLOWED_ROOTS` variable (separated by `;`) or `allowed_roots` in
a `config.json` here (copy `config.example.json`).

## Test

```powershell
.\.venv\Scripts\python tests\test_extra_servers.py
```
