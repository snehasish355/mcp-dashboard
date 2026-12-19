# test-runner

Runs a project's tests on your PC and gives Claude only the failures and totals, so a long
build log does not use Claude tokens. It does not use a model.

| Tool | What it does |
|---|---|
| `find_test_projects(path)` | Lists the projects with tests below a folder |
| `run_tests(path, only="", kind="", timeout_seconds=300)` | Runs the tests |

| Project | Recognised by | What runs | What you need installed |
|---|---|---|---|
| Java, Spring | `pom.xml` | `mvnw.cmd test` or `mvn test` | Java; Maven if there is no wrapper |
| Java, Kotlin, Android | `build.gradle(.kts)` | `gradlew test` (Android: `testDebugUnitTest`) | Java; the Android SDK for Android |
| React, React Native, TypeScript | a `test` script in `package.json` | `npm test` | Node.js, and `npm install` done |
| Python | `tests/test_*.py`, `pyproject.toml` and so on | `pytest`, else `unittest` | Python; the project's `.venv` is used if present |

`JAVA_HOME` is found automatically if it is not set.

iOS apps written in React Native can be unit tested here with `npm test`. Building or running
an iOS app needs a Mac, or a cloud build service such as Expo EAS.

## Safety

Running tests **runs the project's code**. Only allow folders with code you trust. The server
runs only the commands above, never a command written by Claude, stops a run at its time
limit, and keeps the last run's full output in `data\test-runner\last-run.log`.

## Register

Set the folders it may work in, separated by `;`. In PowerShell, one line:

```powershell
claude mcp add test-runner --scope user --env "ALLOWED_ROOTS=C:\Projects" -- C:\Projects\mcp-dashboard\.venv\Scripts\python.exe C:\Projects\mcp-dashboard\servers\test_runner\server.py
```

For Claude Desktop, add the same command, path and `ALLOWED_ROOTS` as for `ollama-local` in
the [main README](../../README.md#register-with-claude-desktop).

Then ask: "Use run_tests on C:\Projects\my-app".
