# symonconf

Inspect an operator-selected workspace and read lines from individual files you approve. The PowerShell launcher and the local MCP stdio adapter share the same file policy.

## PowerShell

Use Windows x64 and the Studio CPython 3.14 virtual environment from the main README. Install from [requirements.txt](../../../requirements.txt), which pins `pywin32==312` and includes [requirements.lock](../../../requirements.lock) with `mcp==1.30.0`. These commands check this checkout's status and read its first four README lines.

~~~powershell
Set-Location 'S:\SymonStudio'
.\symonconf.ps1 status --root 'S:\SymonStudio' --allow README.md
.\symonconf.ps1 read --root 'S:\SymonStudio' --allow README.md --path README.md --start-line 1 --line-count 4
~~~

The status JSON contains `status`, the workspace directory name and the sorted `approved_files` list. Each read returns `path`, `start_line`, `total_lines` and `text`. Successful commands exit 0. A refused file exits 1 and writes the reason to stderr.

Paths are exact and workspace-relative, with forward slashes between directories. Repeat `--allow` for up to 100 files or omit it for status only. The reader checks file and directory handles, rejects links and sensitive names such as `.env` or `private-key.md`, and limits each file to 256 KiB of UTF-8 text and each response to 100 lines and 16,000 characters. Approvals follow the exact path through ordinary edits or replacements. Review the files you approve, including replacements, for sensitive contents.

If your PowerShell policy blocks script launch, use this equivalent command with the same options.

~~~powershell
.\.venv\Scripts\python.exe -I -B .\services\connectors\workspace\symonconf.py status --root 'S:\SymonStudio' --allow README.md
~~~

Leave `--gateway-port` unset for a status operation with no network probe. If you explicitly select a port for the Task 2 Studio gateway, status also reports its `GET /health` at `127.0.0.1`. A refused connection or malformed HTTP response is reported as `gateway.status=unavailable` while the workspace status remains available.

## Local MCP

Use [the opt-in configuration](symonconf.example.json) in a desktop client that supports local stdio servers. It launches Studio's Python by absolute path. Edit `--root` and repeat `--allow` for the exact files you want the client to see. The server exposes `workspace_status`, `list_approved_files` and `read_approved_file`. The approved root, files and optional gateway port come from the launch arguments.

Run the real stdio and CLI smoke from the checkout root.

~~~powershell
.\.venv\Scripts\python.exe -I -B .\services\connectors\workspace\smoke.py
~~~

The smoke creates disposable files, negotiates MCP initialization, checks the actual tool results and verifies refusal of unapproved requests. It closes the owned stdio server and observes its exit.

To roll back a client setup, remove only the `symonconf` MCP entry and restart that client so it closes the stdio child. For a one-off command, the process exits when the command finishes.

## Desktop Commander workflows

This slice covers workspace status and selected source excerpts. Desktop Commander still handles terminal commands, filesystem discovery, writes, file management and remote sessions. Remote pairing, approval policies for remote operators, and Studio's browser connector integration are future work. Configure this local adapter alongside Desktop Commander.
