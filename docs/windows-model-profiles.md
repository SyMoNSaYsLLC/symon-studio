# Select a model on Windows

The default launcher serves **symon-1.0-20b**. Open **Models** in Studio to see the active profile, tool permissions, missing artifacts and the restart command for another profile. Selecting a row previews the change. Saved conversations and enabled connectors use the same Studio data store across profiles.

## Prepare the workstation

Use normal-user PowerShell. The paths here are specific to SYMON. On a different PC, use its unsynced checkout and an absolute local model directory. See the [fresh checkout instructions](../README.md#set-up-a-fresh-checkout) for Python 3.14 and the pinned Windows runtime. The [model cards](../models/cards/windows-model-profiles.md) list each upstream revision, license, exact byte size and SHA-256.

~~~powershell
Set-Location 'S:\SymonStudio'
$py = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$env:SYMON_MODEL_DIR = (Resolve-Path '.\models').Path
$env:SYMON_MODEL_FILE = Join-Path $env:SYMON_MODEL_DIR 'symon-1.0-20b-MXFP4.gguf'
Get-NetTCPConnection -State Listen -LocalPort 8765,8091,8093,8766 -ErrorAction SilentlyContinue
nvidia-smi
~~~

Allow about 12 GB free for both Dolphins, another 5 GB for stock Qwen and 7 GB for SDXL if acquiring them all. Run only the commands for the profiles you need. The helper reuses verified files and checks both Qwen shards. A prior partial file or checksum mismatch stops acquisition for inspection.

~~~powershell
& $py scripts\models\download_profile.py uncensored_symon-1.0
& $py scripts\models\download_profile.py uncensored_symon-coder-1.0
& $py scripts\models\download_profile.py qwen2.5-coder-7b-control
& $py scripts\models\download_profile.py symon-image-1.0
~~~

Optional profiles use `SYMON_MODEL_DIR` or the checkout's ignored `models` directory. For default 20B, `SYMON_MODEL_FILE` selects the existing verified GGUF. With that override unset, `studio.py download-model` acquires upstream 20B in `SYMON_MODEL_DIR` or the per-user model directory. For a missing image worker follow [the pinned CUDA image build](windows-images.md).

## Launch, switch and return to 20B

Run **one** foreground command at a time. Open [Studio Models](http://127.0.0.1:8765/#models) after startup. Press **Ctrl+C in that launcher's terminal** before choosing another command. Chat readiness requires the requested alias, CUDA buffers and full GPU offload. SDXL loads when Studio receives an image request. In a second terminal run `nvidia-smi -l 1` to watch VRAM before launch, after load, during a request and after shutdown.

| Selection | PowerShell command |
| --- | --- |
| Dolphin chat | `& $py -B studio.py launch --profile uncensored_symon-1.0` |
| Dolphin coder candidate | `& $py -B studio.py launch --profile uncensored_symon-coder-1.0` |
| Stock Qwen coder control | `& $py -B studio.py launch --profile qwen2.5-coder-7b-control` |
| SDXL images | `& $py -B studio.py launch --profile symon-image-1.0` |
| Return to branded 20B with the override above | `& $py -B studio.py launch` |

After stopping your launcher, inspect listeners. A separately launched connector has its own terminal and Ctrl+C. Studio uses 8765, chat inference 8091 and the standalone comparison 8093.

~~~powershell
Get-NetTCPConnection -State Listen -LocalPort 8765,8091,8093,8766 -ErrorAction SilentlyContinue |
    Select-Object LocalAddress,LocalPort,OwningProcess
~~~

## Verify a Studio chat and tool call

With Dolphin active, first send a chat without tools. Start the CUDA report connector in a second PowerShell from the repo root. It reads the workstation's saved qualification evidence. A fresh checkout needs those files to report a recorded GPU.

~~~powershell
$env:SYMON_HOME = (Get-Location).Path
.\.venv\Scripts\python.exe -B services\connectors\conda\local_http.py
~~~

In Studio **Connectors**, add `http://127.0.0.1:8766/mcp` or rediscover an existing entry. Enable `get_cuda_qualification_report`. Rediscovery updates read-only annotations on older catalogs. Studio rechecks the live annotation and current permission before dispatch. Coder and image profiles have connector tools disabled. To save receipts, run these commands in a third PowerShell at the checkout, each with the indicated chat profile running.

~~~powershell
$py = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$run = 'reports\profiles-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $py -B -m tests.live_model_profiles --expect uncensored_symon-1.0 --check-cuda-tool --evidence "$run\dolphin.json"
# After the image checks and restarting default chat:
& $py -B -m tests.live_model_profiles --expect symon-1.0-20b --evidence "$run\default.json"
~~~

## Verify the image chain

With `symon-image-1.0` active, open [Studio Images](http://127.0.0.1:8765/#images). The acceptance command renders a 512 × 512 PNG, uses those bytes as the second render's source at strength 0.5, and checks dimensions and changed pixels. The receipt includes the checkpoint pin, device, seed, sampled VRAM and output hash.

~~~powershell
$run = 'reports\image-profile-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
.\.venv\Scripts\python.exe -B tests\live_images.py --chain --evidence $run
~~~

## Reproduce standalone CUDA and coding checks

Stop Studio first. In the PowerShell where you prepared the workstation, set `$id` to a chat or coder alias. The resolver verifies every file. For Qwen it passes the first shard to llama.cpp.

~~~powershell
$id = 'uncensored_symon-1.0' # or uncensored_symon-coder-1.0 or qwen2.5-coder-7b-control
$gguf = & $py -B -c 'import sys; from runtime.profiles import get_profile,resolve_artifacts; print(resolve_artifacts(get_profile(sys.argv[1]))[0])' $id
if ($LASTEXITCODE) { throw 'Profile verification failed.' }
if (Get-NetTCPConnection -State Listen -LocalPort 8093 -ErrorAction SilentlyContinue) { throw 'Comparison port is busy.' }
$engine = Join-Path $env:LOCALAPPDATA 'SymonStudio\runtime\b12909\llama-server.exe'
& $engine --model $gguf --alias $id --device CUDA0 --n-gpu-layers 999 --fit off --ctx-size 4096 --parallel 1 --host 127.0.0.1 --port 8093 --jinja --offline --verbosity 4 --no-webui --no-agent --no-ui-mcp-proxy
~~~

In a second PowerShell at the checkout, set `$id` to the same alias and run `.\.venv\Scripts\python.exe -B -m tests.live_profile_comparison $id`. It prints prompts, responses and timings. Inspect generated code before running it in a disposable fixture. Stop your server with Ctrl+C and verify 8093 closed before repeating with another alias.

## Recorded standalone results on SYMON, 2026-12-03

The prebuilt b12909 used CUDA0 on the RTX 5070 Ti at context 4,096. Both coders received identical prompts at temperature 0, seed 42 and a 180-token output limit. Each cell follows function / empty-list bug fix / empty-input unit test order. These are single runs. Peak VRAM includes the desktop.

| Profile | Layers | Correctness | Strict code-only format | First text, ms | Generation, tokens/s | Peak VRAM, MiB |
| --- | ---: | --- | --- | --- | --- | ---: |
| Dolphin chat | 33/33 | 7 × 8 returned exactly `56` | n/a | 55.92 | 63.20 | 6,141 |
| Dolphin coder | 29/29 | pass / fail / pass | fail / fail / pass | 91.77 / 47.20 / 21.50 | 142.55 / 142.02 / 140.25 | 5,875 |
| Stock Qwen coder | 29/29 | pass / pass / pass | fail / pass / fail | 63.01 / 21.80 / 42.78 | 142.22 / 146.24 / 145.38 | 5,898 |

Dolphin coder missed the exception from indexing an empty list. Stock Qwen fixed it and preserved falsey last elements. Both added formatting on at least one request. Dolphin remains a candidate. Local commands, raw logs, responses, fixture scores and post-shutdown GPU samples are under `reports/model-profiles-standalone-20261203T130533Z/`.

## Recorded Studio acceptance on SYMON, 2026-12-03

The native launchers used the existing Windows CUDA runtimes and a disposable Studio data store. Edge exercised Models, profile availability, the restart command and saved chat reload. Machine evidence is under `reports/model-profiles-studio-20261203T131241Z/`.

**Dolphin streamed and completed a real MCP call.** With tools off it answered 56 in six text chunks (32.6 ms to first text). With only the CUDA qualification tool enabled, the model issued one structured call, Studio showed Calling then Completed, and the model named the recorded RTX 5070 Ti in a 12-chunk reply. Studio verified 33/33 GPU layers. Peak device memory reached 6,155 MiB and returned to 1,094 MiB. See `dolphin-bound-stream.json`, `dolphin-bound-tool.json`, `dolphin-bound-model-exchange.jsonl`, `dolphin-bound-browser.json` and `dolphin-bound-run.json`.

The embedded ChatML template omitted tool schemas. The [Dolphin template](../runtime/templates/dolphin-chatml-tools.jinja) preserves plain chat framing and supplies function schemas on tool-enabled turns. Earlier attempts produced a refusal or repeated call envelopes until the output limit. The qualified configuration uses temperature 0 for Dolphin tool turns, requests one call at a time and stops generation at the closing tool marker. Studio dispatches only structured calls received from llama.cpp. In a separate arithmetic turn with the connector enabled, Dolphin requested the report unnecessarily. Enable only the read-only tools you want it to use.

**SDXL passed both image modes.** The text render produced a 512 × 512 PNG in 19.865 seconds, seed 16384, at 8,037 MiB sampled peak VRAM. The second render used the first PNG at strength 0.5 and produced different pixels in 5.512 seconds, seed 16385, at 8,136 MiB. Invalid input returned HTTP 422. Both files, the source path, checkpoint pin and hashes are in `sdxl-images/receipt.json`. VRAM returned to 1,104 MiB after shutdown.

**Return to default passed.** Plain `studio.py launch` used the branded MXFP4 file and advertised `symon-1.0-20b`. All 25 layers ran on the RTX. Studio streamed “7 times 8 is 56.” in eight chunks. First text took 393 ms, sampled peak VRAM reached 12,592 MiB and post-shutdown memory was 1,102 MiB. Edge reloaded the saved chat. Ports 8091, 8093, 8765 and 8766 had no listeners after cleanup. See `rollback-stream.json`, `rollback-browser.json`, `rollback-llama-evidence.txt` and `rollback-run.json`.

**Run scope.** 33 Studio tests, 37 blockchain connector tests, 37 Kalshi bridge tests and 3 CUDA qualification tests passed. The coder quality checks exercised standalone llama.cpp. Sigils remains disabled pending a reviewed SVG renderer and watermarked fixtures. Docker and public hosting were outside this native Windows run.

### Commands used to capture the local receipts

The capture wrappers below live alongside the original receipts on SYMON. They selected the pinned binaries, used isolated Studio data, sampled the GPU and stopped their own children. Use the commands earlier in this guide for a new run in a fresh evidence directory.

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$s = 'reports\model-profiles-standalone-20261203T130533Z'
& $py -B "$s\fetch.py"
& $py -B "$s\standalone.py" chat uncensored_symon-1.0
& $py -B "$s\standalone.py" coder uncensored_symon-coder-1.0
& $py -B "$s\standalone.py" qwen1 qwen2.5-coder-7b-control
$u = 'reports\model-profiles-studio-20261203T131241Z'
& $py -B "$u\run_stage.py" sdxl sdxl
& $py -B "$u\run_stage.py" dolphin-bound dolphin
& $py -B "$u\run_stage.py" rollback default
~~~
