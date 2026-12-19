# git-guard

Stops a push from publishing who you are, or a secret.

| Tool | What it does |
|---|---|
| `check_repo` | Checks uncommitted changes and unpushed commits. `whole_history` also checks what is already pushed; `review` adds the local model's comments |
| `install_push_hook` | Makes Git run the same checks on every push of a repository, including pushes you make yourself |

## What it looks for

- Commit and tag emails that are not no-reply addresses.
- Email addresses in code, commit messages and file names.
- Your Windows user name (so also paths such as `C:\Users\<name>`) and this PC's name.
- The words in `private_words`: your real name, phone number, address, employer.
- Private keys, common API tokens, passwords written in the code, `.env` and key files.
- Files over 5 MB.

Matches are masked in the report.

## Set up

Copy `config.example.json` to `config.json` in this folder and edit it. `config.json` is
ignored by Git. Your name and phone number are only checked if you list them.

| Setting | Meaning |
|---|---|
| `allowed_roots` | Folders the tools may read (or set the `ALLOWED_ROOTS` variable) |
| `private_words` | Words that must never be published. Whole words, any capitals |
| `allowed_emails` | Addresses you are happy to publish |
| `allow` | Exact text to ignore, for false alarms |
| `max_file_mb` | The large-file limit |

Then ask Claude to "install the git-guard push hook" in each repository you want protected.

## Limits

- The hook protects only repositories where it is installed. `git push --no-verify` skips it,
  and so do uploads made on the GitHub website.
- It reads text. It does not see inside images, PDFs or zip files, such as a photo's location
  or a document's author.
- It cannot know every kind of secret, or words you did not list.
- Your GitHub user name is public on every commit, by design.
- Something already pushed stays in the history until you rewrite it. Change a leaked
  password or key at once.

## Test

```powershell
.\.venv\Scripts\python tests\test_git_guard.py
```
