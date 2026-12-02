# symonconf

Inspect an operator-selected workspace and read lines from individual files you approve. The PowerShell launcher and the local MCP stdio adapter share the same file policy.

## PowerShell

Use the Studio Python environment from the main README. These commands check this checkout's status and read its first four README lines.

~~~powershell
Set-Location 'S:\SymonStudio'
.\symonconf.ps1 status --root 'S:\SymonStudio' --allow README.md
.\symonconf.ps1 read --root 'S:\SymonStudio' --allow README.md --path README.md --start-line 1 --line-count 4
~~~

The status JSON contains `status`, the workspace directory name and the sorted `approved_files` list. Each read returns `path`, `start_line`, `total_lines` and `text`. Paths are exact and workspace-relative, with forward slashes between directories. Repeat `--allow` for up to 100 files or omit it for status only. The reader checks file and directory handles, rejects links, and limits each file to 256 KiB of UTF-8 text and each response to 100 lines and 16,000 characters. Review each approved file before giving a client access.

Leave `--gateway-port` unset for a status operation with no network probe. If you explicitly select a port for the Task 2 Studio gateway, status also reports its `GET /health` at `127.0.0.1`. An unavailable gateway is reported separately and file approval and reading still work.

## Local MCP

Use [the opt-in configuration](symonconf.example.json) in a desktop client that supports local stdio servers. It launches Studio's Python by absolute path. Edit `--root` and repeat `--allow` for the exact files you want the client to see. The server exposes `workspace_status`, `list_approved_files` and `read_approved_file`. The approved root, files and optional gateway port come from the launch arguments.

Run the real stdio and CLI smoke from the checkout root.

~~~powershell
.\.venv\Scripts\python.exe -I -B .\services\connectors\workspace\smoke.py
~~~

The smoke creates disposable files, negotiates MCP initialization, checks the actual tool results and verifies refusal of unapproved requests. It closes the owned stdio server and observes its exit.

## Desktop Commander workflows

This slice covers workspace status and selected source excerpts. Desktop Commander still handles terminal commands, filesystem discovery, writes, file management and remote sessions. Remote pairing, approval policies for remote operators, and Studio's browser connector integration are future work. Configure this local adapter alongside Desktop Commander.
