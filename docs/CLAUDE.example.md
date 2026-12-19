# Use the local model to save tokens

The `ollama-local` MCP tools run a small local model (`qwen2.5-coder:3b`). When you
only need to understand something, prefer them over loading the content yourself:

| Need | Tool |
|---|---|
| What is in a project folder | `summarize_folder` |
| A question about one file | `ask_file` |
| A summary of one file | `summarize_file` |
| Errors in a long build, crash or server log | `analyze_log` |
| A commit message | `commit_message` |
| Where something is in a large codebase | `index_folder` once, then `search_index` |

- Pass the file **path**. Never paste file contents into `ask_local`; that saves nothing.
- The model is small and can be wrong. Before editing code or reporting a cause as
  fact, check the relevant lines yourself.
- Read the file directly when it is short, or when you are about to edit it.
