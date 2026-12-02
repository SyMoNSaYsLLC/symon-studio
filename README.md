# Symon Studio

Run the SyMoNeuRaL chat interface on Windows with a local RTX 5070 Ti. Studio streams replies from `symon-1.0-20b`, saves conversations in SQLite, and can let the model use tools from HTTPS Streamable HTTP MCP connectors you enable.

**Tested on the target PC:** native GPU chat, live Microsoft Learn MCP and both physical displays. Compose execution is blocked by unavailable WSL 2 virtualization. [Windows acceptance results](tests/WINDOWS-ACCEPTANCE.md)

## Windows setup

The primary stack uses Docker Desktop's local `desktop-linux` context on WSL 2. The default inference image fetches the verified SyMoNeuRaL ELF runtime. The API/gateway and web UI run in separate services. Windows controls the monitor paths and the startup gate. [Source comparison and file-level attribution](SOURCE-REVIEW.md)

Use Windows x64, Git for Windows, CPython 3.14 x64 with the `py` launcher, a CUDA-capable NVIDIA Windows driver, and [Docker Desktop with WSL 2 GPU support](https://docs.docker.com/desktop/features/gpu/). Check `wsl --status`, `docker --context desktop-linux info`, and `nvidia-smi` before switching. WSL 2 virtualization and Virtual Machine Platform must already work. Enabling prerequisites can require administrator access, firmware changes and a one-time reboot. The normal mode switch runs as the desktop user.

Reserve **12 GiB for the model file**, **3 GiB for native comparison tools** if used, and **at least 12 GiB additional Docker build/cache space** as a planning allowance. The GPU needs enough free memory for a full offload, KV cache and compute buffers.

Start in an unsynced local directory. GitHub access to the private repository is required.

```powershell
git clone https://github.com/SyMoNSaYsLLC/symon-studio.git
Set-Location symon-studio
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe studio.py prepare-host
.\.venv\Scripts\python.exe studio.py download-model
.\.venv\Scripts\python.exe studio.py status
.\.venv\Scripts\python.exe studio.py server
Start-Process 'http://127.0.0.1:8765'
```

If you already have the pinned bytes under a house filename, set `$env:SYMON_MODEL_FILE = 'D:\Models\symon-gpt-20b-MXFP4.gguf'` **before download-model and server**. The command verifies the file in place. A different digest requires a separate provenance record and reviewed pin. The container gets a read-only mount of that one file. The `studio_data` named volume survives mode changes. Keep the per-user connector key at `%LOCALAPPDATA%\SymonStudio\host\connector.key` alongside any backup of the container database.

### Switching modes

```powershell
.\.venv\Scripts\python.exe studio.py status
.\.venv\Scripts\python.exe studio.py gaming
.\.venv\Scripts\python.exe studio.py server
```

Server mode validates the original Windows CCD layout, saves it outside Git, and activates the AMD DisplayPort output as primary. It requires exactly one active AMD DP display and one NVIDIA display in extended desktop mode. The RTX stays enabled. The model supervisor identifies the RTX, checks all layers and positive CUDA buffers, then requires a real completion with the expected alias. Only then does the controller start the loopback web ingress. A Windows watchdog checks the AMD output during server mode. Startup errors trigger recovery.

Gaming mode closes the Studio web service, checks that the Studio endpoint has stopped answering HTTP, and removes only the owned Compose project. The controller verifies container exit and the drop in GPU memory before reporting success. WDDM/WSL GPU usage is an aggregate reading; competing allocations can keep the release check from passing. The original display paths are restored even on a failed cleanup check. The project has no configured external route. Its only Docker port binding is `127.0.0.1:8765`. The controller never edits DNS, tunnels, adapters or unrelated WSL distributions.

Manual display recovery works without Docker:

```powershell
.\.venv\Scripts\python.exe studio.py restore-display
```

If AMD is unplugged, recovery attempts the saved NVIDIA output, retains the original snapshot and asks you to reconnect AMD before retrying. `restore-display` affects displays only. `gaming` also closes Studio.

### Native Windows comparison

To compare the pinned upstream CUDA runtime or use the web app while WSL is unavailable, run these commands **instead of server** with the same checkout and model. This explicit path shares the Studio port. Stop it with Ctrl+C before using Compose.

```powershell
.\.venv\Scripts\python.exe studio.py download-runtime
.\.venv\Scripts\python.exe studio.py launch
```

In a second PowerShell window:

```powershell
Start-Process 'http://127.0.0.1:8765'
Invoke-RestMethod 'http://127.0.0.1:8765/health' | ConvertTo-Json -Depth 4
```

Send **Write one sentence about why GPU memory matters for local inference.** Watch the reply appear, reload the page, and reopen it under **Saved conversations**. The model and API use loopback within the same network namespace.

## Add a connector and call it

The Kalshi server lives in this repository and runs as a separate Python process. Studio connects through its backend MCP client. The Windows loopback check starts a temporary Caddy and bridge, verifies OAuth discovery and denial of anonymous account reads, and exits. Public HTTPS and a signed-in Claude account read require a separate deployment. [Windows setup and cutover proposal](deploy/kalshi/windows/README.md) · [Integration results](tests/KALSHI-WINDOWS.md) · [Bridge source and tests](services/kalshi-mcp/README.md)

1. Open **Connectors**. **Add connector** starts with `https://symoneural.com/mcp/kalshi`. Submit the URL. Studio initializes a real MCP session and lists its tools.
2. If the server requests OAuth, select **Sign in** and complete the provider's consent screen. For a manually issued bearer token, expand **Bearer token** when adding the URL. The backend encrypts bearer tokens and OAuth client information. Compose uses a separately mounted Fernet key. The native comparison uses Windows DPAPI. Use the same URL to update a token.
3. On a successful discovery, check one read-only tool. All tools start disabled. Ask for a lookup that needs that tool and name it in the prompt. The transcript shows **Calling**, then **Completed** or **Failed**, followed by the model's answer.
4. If Kalshi cannot be reached, its connector shows the discovery error. For an independent live check, add [Microsoft Learn MCP](https://learn.microsoft.com/en-us/training/support/mcp) at `https://learn.microsoft.com/api/mcp`. Enable only `microsoft_docs_search` and ask **Use microsoft_docs_search to look up the PowerShell Get-Location cmdlet. In one sentence tell me what it returns.** This sends the model's search terms to Microsoft.

Only checked tools on connected connectors are described to the model. The backend checks permission again at dispatch. Tool schemas, prior turns and results share the 4,096-token context. Start a fresh conversation or disable unused tools if a prompt is too large. Recent model context includes up to four previous completed turns. Full saved conversations remain available in the sidebar.

## Model and runtime

| Item | Pin |
| --- | --- |
| UI and local API model ID | `symon-1.0-20b` |
| Artifact | [ggml-org/gpt-oss-20b-GGUF](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/tree/41e8a94d15d62070b36cf4553a0250717ecf46b8) · `gpt-oss-20b-MXFP4.gguf` |
| GGUF revision | `41e8a94d15d62070b36cf4553a0250717ecf46b8` |
| SHA-256 | `27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901` |
| File size | 12,109,566,624 bytes (11.28 GiB) |
| Default file | `%LOCALAPPDATA%\SymonStudio\models\gpt-oss-20b-MXFP4.gguf` |
| Compose runtime | SyMoNeuRaL `llm-engine-619b918f` (CUDA 13), verified tarball SHA-256 `54a124a7c6b968b1f9f0938edcc6f218fdd83da9f646dba0b333e5b09d3a7afa` |
| Windows x64 comparison runtime | [llama.cpp b12909](https://github.com/ggml-org/llama.cpp/releases/tag/b12909), CUDA 13.5, source `04586184cedb8802623b81e025355f4fa1b0050f` |

To override the model location, set `$env:SYMON_MODEL_DIR = 'D:\SymonModels'` in the shell before **both download and launch**. Choose a local, unsynced folder outside Git. The downloader checks the publisher hash before installing the file. Studio verifies it again on launch. [Runtime archive hashes](runtime/README.md) · [Model card and notices](model_cards/symon-1.0-20b.md)

## API and storage

- **Studio** at `http://127.0.0.1:8765` serves the UI, `/health`, `/v1/models` and `POST /api/chat`. Post JSON with `prompt` and an optional saved `chat` ID. The response is newline-delimited JSON with `text`, `tool`, and terminal `done` or `error` events.
- **Native comparison model API** at `http://127.0.0.1:8091/v1` provides OpenAI-compatible chat completions and model listing. The Studio endpoint manages permissions, MCP calls and saved chats.
- **Native data** lives under `%LOCALAPPDATA%\SymonStudio`. The database at `data\studio.sqlite3` contains chat history, tool results, connector settings and DPAPI-protected credentials. Chat text and tool results are stored as ordinary SQLite data. Only enabled tool arguments go to the selected connector during a call.
- **Troubleshooting**. For a port conflict, close the previous Studio instance. For a CUDA/offload failure, check `nvidia-smi`, free VRAM and rerun the launcher. If a downloaded file fails verification, move that file aside and run the matching download command again.

## Source map

| Directory | Contents |
| --- | --- |
| [web/](web/README.md) | Original website assets, chat and connector screens |
| [studio_app/](studio_app/README.md) | FastAPI boundary, streaming and SQLite conversations |
| [runtime/](runtime/README.md) | Artifact pins, Windows launcher and GPU evidence |
| [connectors/](connectors/README.md) | Remote MCP discovery, sign-in, permissions and dispatch |
| [services/kalshi-mcp/](services/kalshi-mcp/README.md) | Per-user OAuth bridge, five read-only Kalshi tools, upstream tests and MIT license |
| [model_cards/](model_cards/README.md) | Weight provenance and license notices |
| [deploy/](deploy/README.md) | Digest-pinned Studio images, loopback web ingress and Windows Kalshi service templates |
| [tests/](tests/README.md) | Offline checks and live Windows acceptance |

The supplied [Studio bundle](https://drive.google.com/file/d/1DyW-PyDlmkRkjsxiNcz_9daDOQJTQQEe/view) and [website backup](https://drive.google.com/drive/folders/1gOcl_65J_4csrJtUrlsJxH6bn7UJH72t) are the starting sources. Original revisions and file hashes are in [SOURCE-REVIEW.md](SOURCE-REVIEW.md).
