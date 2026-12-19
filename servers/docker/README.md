# docker

Container status and only the errors from logs.

| Tool | What it does |
|---|---|
| `list_containers` | State, image and ports of every container |
| `container_errors` | Only error and warning lines from a container's recent log |
| `restart_container` | Restarts one container |

Needs Docker Desktop running. It cannot create, remove or run commands in containers.
Password and token values in log lines are hidden, but not every secret can be recognised.

## Test

```powershell
.\.venv\Scripts\python tests\test_extra_servers.py
```
