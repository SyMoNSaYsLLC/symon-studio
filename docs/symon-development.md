# Symon Studio development and source tools

Studio is the MCP client. During chat it advertises only the enabled tools permitted by the active model, assembles the runtime's streamed function calls, dispatches through the MCP SDK, and returns results to the same conversation. Provider credentials stay in the backend. Adding a connector starts discovery. Each tool starts disabled.

## Connect local and remote sources

Open **Connectors** in Studio. These choices reach different sources.

| Choice | What it can read | Setup |
| --- | --- | --- |
| Symon runtime sources (local stdio) | The tracked source review, model cards, Windows profiles, native runtime and vLLM guides | Choose it in **Local stdio server**, click **Add connector**, enable `list_approved_files` and/or `read_approved_file`. Studio launches the bundled workspace reader with an explicit file allowlist. |
| Symon Conda / CUDA | The host's saved qualification report and evidence integrity | Start `.\.venv\Scripts\python.exe -B services\connectors\conda\local_http.py`, add the CUDA preset and enable `get_cuda_qualification_report`. |
| GitHub repositories | Repository content visible to the supplied credential | Use the GitHub repositories preset and a scoped GitHub token authorized for the repositories you intend to read. The preset uses the official repositories-only, read-only endpoint. [GitHub setup](https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md) |
| Google Drive | Files accessible to the selected Google account and the provider's restricted `v1self` endpoint | Use the Google Drive preset and a current access token from your authorized Google Drive MCP OAuth client with read access. Use Google's app registration and consent procedure. Re-add the same URL with a renewed token when it expires. [Google setup and OAuth prerequisites](https://developers.google.com/workspace/drive/api/guides/configure-mcp-server) |

For the two cloud presets Studio filters discovery to tools marked read-only and rechecks that annotation before dispatch. The Drive endpoint is Google's fallback for hosts without form elicitation. Availability and account access are controlled by Google. Desktop agent credentials belong to the respective client. Enter any Studio bearer token in the local Connectors form. Signed-in discovery and a successful content read are distinct checks.

**Try a source-backed chat.** In 20B or Dolphin, ask “Read the first 20 lines of SOURCE-REVIEW.md using the enabled source reader. Which runtime did we keep for Linux?” Check for **Calling**, **Completed** and the answer after the result. The historical records point to the Studio bundle, OneDrive and iCloud candidates, and SyMoNeuRaL-Server. The reviewed Linux ELF is pinned independently of the native Windows llama.cpp build. [Source comparison](../SOURCE-REVIEW.md)

To use project-specific local files such as an exported chat or a synced Drive document, add an operator-selected stdio entry. Save this JSON outside the checkout and replace both example paths with your installed Python and workspace reader paths. Place only the intended source notes in the chosen directory.

~~~json
{
  "mcpServers": {
    "project-notes": {
      "command": "C:/path/to/symon-studio/.venv/Scripts/python.exe",
      "args": ["-I", "-B", "C:/path/to/symon-studio/services/connectors/workspace/server.py",
               "--root", "C:/path/to/approved-notes", "--allow", "runtime-history.md"]
    }
  }
}
~~~

Set `$env:SYMON_STDIO_CONFIG = 'C:\path\to\local-mcp.json'` before starting Studio. Select **project-notes** from **Local stdio server**, discover and enable the bounded read tool. Other installed stdio MCP servers use the same explicit executable and string arguments. Studio reads this operator file once per process. Local programs execute as the Windows desktop user. The browser and model receive registry IDs and tool schemas. A private chat link needs access in its owning client or an intentionally exported source note.

## CUDA evidence and model development

On SYMON, the qualification record at `reports/cuda-qualification-20261202/QUALIFICATION.md` separates compiler and kernel checks, memory bandwidth, real inference, CUDA profiling and same-source runtime comparisons. Read it through the CUDA connector. The archived NVIDIA references, CUDA 13.0.3 and 13.5 environments, Nsight and sample builds are workstation inputs. The readable Drive source-review and vLLM lab copies were cross-checked against the local notes. The unversioned vLLM source archive is a reading reference.

- Pin the model, processor/projector, runtime and training data. Record the upstream publisher and license. A Symon alias identifies a Studio integration.
- Establish a baseline with the actual runtime and a task appropriate to the model. Record first visible token, decode throughput, peak device memory, correctness and memory after shutdown.
- Evaluate the effect of one runtime parameter at a time. Keep prompt format, context, model hash, seed and concurrency constant. For an image-capable model, test changing pixels with the same textual input.
- For supervised adaptation, split training and evaluation examples before fitting. Reload the saved adapter on the pinned base, evaluate held-out behavior and compare against the unadapted base. Keep base weights and personal files out of the training set by default.
- Qualify the full application through Studio before promotion. Keep a verified default and a rollback command. An RTX memory high-water mark measures capacity demand. Time and quality determine whether a change helps.

[NVIDIA CUDA tools](https://developer.nvidia.com/cuda-toolkit) · [Nsight Systems](https://docs.nvidia.com/nsight-systems/UserGuide/) · [Windows model profiles and rollback](windows-model-profiles.md)

## Qualification on SYMON

On 2026-12-03, the branded GPT-OSS 20B model called `read_approved_file` through the real Studio stdio client. Studio returned the approved source text to the model. It identified the historic `llm-engine-619b918f` release in 21 streamed chunks. The child process and the Studio listeners closed. To repeat, enable only `read_approved_file` for **Symon runtime sources** and run this from another PowerShell with 20B serving locally.

~~~powershell
$out = 'reports\source-chat-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json'
.\.venv\Scripts\python.exe -B -m tests.live_model_profiles --expect symon-1.0-20b --check-source-tool --evidence $out
~~~

GitHub's repositories endpoint returned HTTP 401 to unsigned initialization. Google's endpoint accepted initialization and listed 12 tools anonymously, then returned HTTP 401 to a private file metadata request. The Codex Drive connector independently read the source review and vLLM lab notes. A signed-in read inside Studio requires its own credential.

| Development result | Evidence |
| --- | --- |
| 20B, chat, both coders, the vision backbone and SDXL, including a controlled microbatch comparison | [Benchmark design, results and acceptance](model-development-evaluation.md) |
| Pixel-conditioned chat, saved conversations and the CUDA projector | [Vision profile and controls](windows-vision.md) |
| Train, reload, convert and serve a small first-party routing adapter against a held-out control | [LoRA training and serving](../scripts/training/README.md) |
| Attaching Studio to a static Linux vLLM base or adapter | [Linux vLLM lab](vllm-lab.md) |
