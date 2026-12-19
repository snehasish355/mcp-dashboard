# doc-reader

Text from PDFs, Word (`.docx`) files and images, read on this PC.

| Tool | What it does |
|---|---|
| `read_document` | A short part of the text |
| `ask_document` | The local model answers a question, so the text is not sent to Claude |

Images use the text recognition built into Windows. A scanned PDF has no text: save the page as an
image. `ask_document` reads only about the first 20,000 characters, and the small model can be
wrong. Text returned by `read_document` goes to Claude, a cloud service.

Allowed folders come from the `ALLOWED_ROOTS` variable (separated by `;`) or `allowed_roots` in
a `config.json` here (copy `config.example.json`).

## Test

```powershell
.\.venv\Scripts\python tests\test_extra_servers.py
```
