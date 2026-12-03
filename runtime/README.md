# Windows CUDA runtime

`config.py` owns the paths, port numbers, model checksum and pinned artifacts. `download.py` downloads the GGUF in verified ranges and verifies the full file before publication. It verifies both runtime archives before extracting them side by side in `%LOCALAPPDATA%\SymonStudio\runtime\b12909`. Downloaded ZIPs live in the sibling `cache` directory.

| Windows x64 asset from [b12909](https://github.com/ggml-org/llama.cpp/releases/tag/b12909) | Bytes | SHA-256 |
| --- | ---: | --- |
| `llama-b12909-bin-win-cuda-13.5-x64.zip` | 234150524 | `c6f4cb461c32fa43694f23dccc6b1300beab1d9ca141b2ff584c6fe97e949fb6` |
| `cudart-llama-bin-win-cuda-13.5-x64.zip` | 426314199 | `c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba` |

`launch.py` starts one model process in a Windows kill-on-close job. It checks that CUDA0 identifies the RTX 5070 Ti, that every offloadable layer is on the GPU, that model/compute/KV buffers are positive, and that the same child owns the model listener and advertises the alias. One generation slot, 4,096 tokens, fit off, GPU layers 999. Startup fails if evidence is missing. The default 20B uses its embedded Jinja chat template. Each optional profile selects its reviewed artifacts and tool policy through the [manifest](model-profiles.json). The [Windows profile runbook](../docs/windows-model-profiles.md) covers Dolphin tool formatting, changing models and restoring the default.

For an update, pin immutable model and release revisions, sizes and SHA-256 values, confirm Windows x64 driver compatibility, then repeat the clean-checkout acceptance. Keep the Linux bundle's provenance through Git history.

For Compose, `host.py` owns project lifecycle, memory checks and the display watchdog. `display.py` uses Windows CCD to capture, validate, apply and restore the original paths and mode arrays. `container_model.py` starts and probes the first-party ELF engine inside WSL 2. Use the native binary only for the explicit comparison workflow.

## Standalone Windows display switch

From the checkout, run the following as the interactive desktop user. The first command saves the current two-monitor layout, selects the AMD DisplayPort monitor as the sole primary display, and leaves both GPU adapters enabled. A per-user guard monitors the target while you run native or WSL Studio. The second command restores the original layout, position and refresh rates.

```powershell
.\.venv\Scripts\python.exe -B studio.py server-display
# When finished
.\.venv\Scripts\python.exe -B studio.py restore-display
```

If the AMD monitor disconnects, the guard attempts to restore visibility on the saved NVIDIA output. Reconnect both original monitors and repeat `restore-display` to recover the full layout. An existing snapshot belonging to another session must be resolved by its owner first.

<!-- repo-navigation -->
**Previous:** [Studio backend](../studio_app/README.md) · **Next:** [follow the request into llama.cpp](../docs/native-runtime-reference.md) · [All routes](../README.md#follow-the-project)
