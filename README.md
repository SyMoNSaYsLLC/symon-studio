# Symon Studio

Local Windows Studio with GPU chat, saved conversations, opt-in images, and MCP tools. On SYMON, the Git checkout and Windows launcher are directly under **`S:\SymonStudio`**. There is no second Studio checkout under `src\`.

## Follow the project

1. **Run Studio:** use [Start on this PC](#start-on-this-pc) if it is already installed, or [Set up a fresh checkout](#set-up-a-fresh-checkout) if it is not. The [Windows runbook](deploy/LOCAL-BRANDED-STUDIO.md) leads you through chat and shutdown.
2. **Change or build Studio:** read the [engineering standard](docs/engineering-standard.md). Follow the code in order: [browser](web/README.md) → [backend](studio_app/README.md) → [runtime](runtime/README.md). If you are changing the engine or model, continue with the [full lifecycle](#full-lifecycle-clone-build-convert-serve-verify). You can skip conversion when starting from a trusted GGUF.
3. **Verify and finish:** use the [tests guide](tests/README.md), then check the [finish line](#finish-line). You do not need to read the whole repository.

### Optional branches

Follow only the branch your task needs. Each guide points back or onward.

- **Symon development:** [connect source tools to chat](docs/symon-development.md), [use an image in chat](docs/windows-vision.md), [train and evaluate a LoRA adapter](scripts/training/README.md), or [compare the measured GPU results](docs/model-development-evaluation.md).

- **Model files and adapters:** [cards](models/cards/README.md) → [onboarding](models/cards/MODEL-ONBOARDING.md). The [routing adapter lab](scripts/training/README.md) includes held-out scores and load commands.
- **Windows UI with a Linux CUDA engine:** [WSL2 setup, isolated launch, acceptance and rollback](docs/windows-wsl-hybrid.md).
- **Tools and troubleshooting:** [scripts](scripts/README.md) → [workstation tools](tools/README.md). The [workspace map](docs/windows-workspace.md) identifies local folders that a clean clone does not include.
- **Connectors and agents:** [connector implementation](services/connectors/README.md), or [agents](agents/placehere.md) → [prompts](prompts/placehere.md) → [skills](skills/placehere.md). [RAG prompts](prompts/rag/placehere.md) are only needed for retrieval work.
- **CLI and loopback gateway:** [Windows build and health check](native/symon-cli/README.md).
- **Local workspace access:** [symonconf PowerShell and opt-in MCP setup](services/connectors/workspace/README.md).
- **Switch models on Windows:** [Dolphin chat, coder comparison, SDXL, and return to 20B](docs/windows-model-profiles.md). Open **Models** in Studio for the active alias, available profiles and restart command.
- **GPU images:** [Windows image setup, model pins, and both image modes](docs/windows-images.md).
- **Sign in with Symon:** [local OpenID Connect pilot](services/identity/README.md).
- **Other engines or deployment:** [native engine reference](docs/native-runtime-reference.md), [vLLM lab](docs/vllm-lab.md), and [deployment](deploy/README.md) are separate from the working Windows quick path.

## Start on this PC

The `S:\` paths below are specific to the SYMON workstation. On a new PC, follow [Set up a fresh checkout](#set-up-a-fresh-checkout).

Use native Windows. It does not require Docker, WSL, or a public proxy.

~~~powershell
Set-Location 'S:\SymonStudio'
$env:SYMON_MODEL_FILE = 'S:\SymonStudio\models\symon-1.0-20b-MXFP4.gguf'
.\.venv\Scripts\python.exe studio.py launch
~~~

Open [Studio on this PC](http://127.0.0.1:8765/) after the terminal confirms GPU offload. Ask **What is 7 times 8? Reply with only the number.** Expect **56**. Run `nvidia-smi -l 1` in a separate PowerShell to watch VRAM. Press **Ctrl+C** in Studio's terminal to stop Studio and its inference process. Connectors started separately have their own terminals.

On the RTX 5070 Ti, the branded file was verified after the move: 25/25 GPU layers offloaded and a real inference request returned `56`. The [Windows runbook](deploy/LOCAL-BRANDED-STUDIO.md) covers local connectors, browser checks, and shutdown.

### Recover the native launch

Use CPython 3.14 x64 and the pinned Windows CUDA 13.5 runtime, llama.cpp `b12909`. The [runtime guide](runtime/README.md) records both archive hashes. The [model card](models/cards/symon-1.0-20b.md) records the verified upstream and branded GGUF hashes.

If launch reports a missing `llama-server.exe`, run the runtime download from the checkout, then retry the same launch command:

~~~powershell
.\.venv\Scripts\python.exe studio.py download-runtime
~~~

The command verifies the two pinned archives and the installed files. If it reports damage in the installed `%LOCALAPPDATA%\SymonStudio\runtime\b12909` directory, stop Studio, move that directory aside, and run the command again. Keep the old directory until the replacement passes the launch check. The usual launch opens loopback ports 8765 for Studio and 8091 for inference. Ctrl+C releases both.

To return to a previously downloaded upstream GGUF, run the following in the same PowerShell session:

~~~powershell
Remove-Item Env:SYMON_MODEL_FILE -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe studio.py launch
~~~

By default Studio looks under `%LOCALAPPDATA%\SymonStudio\models`, or uses the absolute `SYMON_MODEL_DIR` from that session. Saved conversations are under `%LOCALAPPDATA%\SymonStudio\data\studio.sqlite3`.

### Set up a fresh checkout

Use Windows x64, Git, CPython 3.14 x64, a compatible NVIDIA driver, and an unsynced local checkout. Clone into a new empty location if you do not already have the repo. Allow about 12 GiB for the default model plus space for the runtime and environment. The repository is private; sign in to GitHub through your normal Git credential manager. No pre-existing Studio checkout, build output or weights are required.

~~~powershell
git clone https://github.com/SyMoNSaYsLLC/symon-studio.git
Set-Location symon-studio
py -3.14 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt
& $py studio.py download-runtime
& $py studio.py download-model
& $py studio.py launch
~~~

The download command gets the pinned **upstream** MXFP4 GGUF by default; it does not recreate the branded file. A separately available, verified branded file is selected by setting `SYMON_MODEL_FILE` before native launch. See the [model card](models/cards/symon-1.0-20b.md) for both artifacts, their checksums and notices. Neither the branding nor the served alias changes the weights.

## Full lifecycle: clone, build, convert, serve, verify

The fresh-checkout commands above install Studio's Python application and download the known-good runtime and GGUF. The steps below are the **developer path** for an engine or model you want to qualify yourself. Keep each candidate separate from the working setup.

### 1. Build a Windows CUDA engine from source (optional)

Skip this for the first chat. The quickstart downloads the verified prebuilt engine, so it needs the NVIDIA driver but not a compiler, CUDA Toolkit, Docker, or WSL. This section builds a **candidate** without replacing that engine.

Open an x64 Visual Studio Developer PowerShell with the C++ build tools installed. Install CMake, Ninja, and a CUDA Toolkit compatible with the driver and compiler. Confirm they are visible with `Get-Command git,cmake,ninja,cl,nvcc` and record `nvcc --version`. The example target `120a-real` is for the qualified RTX 5070 Ti profile; do not assume it applies to another GPU. See the [pinned upstream build guide](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/docs/build.md) for platform prerequisites and other targets.

~~~powershell
# Run in the root of your Studio checkout.
$pin = '04586184cedb8802623b81e025355f4fa1b0050f'
$src = Join-Path $PWD 'src\llama.cpp-04586184'
$build = Join-Path $PWD 'build\llama-04586184-cuda-candidate'
if (Test-Path -LiteralPath $build) { throw 'Use a fresh build directory' }
if (!(Test-Path -LiteralPath $src)) {
    git clone https://github.com/ggml-org/llama.cpp.git $src
    if ($LASTEXITCODE) { throw 'llama.cpp clone failed' }
    git -C $src checkout --detach $pin
    if ($LASTEXITCODE) { throw 'llama.cpp checkout failed' }
}
if ((git -C $src rev-parse HEAD) -ne $pin) { throw 'Unexpected engine revision' }
if (git -C $src status --porcelain) { throw 'Engine source has local modifications' }
$nvcc = (Get-Command nvcc.exe -ErrorAction Stop).Source
$cudaRoot = Split-Path (Split-Path $nvcc)
cmake -S $src -B $build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_CUDA_COMPILER=$nvcc" "-DCUDAToolkit_ROOT=$cudaRoot" -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=120a-real -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_UI=OFF -DLLAMA_BUILD_TESTS=OFF
if ($LASTEXITCODE) { throw 'CUDA configure failed' }
cmake --build $build --target llama-server --parallel 6
if ($LASTEXITCODE) { throw 'CUDA build failed' }
$server = Join-Path $build 'bin\llama-server.exe'
if (!(Test-Path -LiteralPath $server -PathType Leaf)) { throw 'Expected llama-server.exe not found' }
$env:Path = (Split-Path $nvcc) + ';' + (Join-Path $cudaRoot 'Library\bin') + ';' + $env:Path
& $server --list-devices
if ($LASTEXITCODE) { throw 'Candidate cannot enumerate devices' }
~~~

Expected output: a candidate `llama-server.exe` and the target GPU listed as a CUDA device. Record the tool versions and CMake arguments with the candidate evidence. This portable command sequence is separate from the previously qualified host-specific recipe; it is not yet a clean-machine build receipt.

### 2. Convert a Hugging Face checkpoint to GGUF

Skip this for a trusted existing GGUF. For a supported BF16 checkpoint, download the pinned snapshot, including tokenizer, model config, and shards; convert to BF16 GGUF; then quantize from that GGUF. This worked-example recipe uses [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775) as a small training exercise, not as the new Studio default. Use a separate Python 3.12 x64 environment for the pinned converter.

~~~powershell
$src = Join-Path $PWD 'src\llama.cpp-04586184'
if (!(Test-Path -LiteralPath (Join-Path $src 'convert_hf_to_gguf.py'))) {
    throw 'Prepare the pinned llama.cpp source in step 1 before converting.'
}
$id = 'qwen25-05b-7ae5576'
$work = Join-Path $PWD "models\work\$id"
if (Test-Path -LiteralPath $work) { throw 'Use a fresh candidate directory' }
New-Item -ItemType Directory -Path $work -Force | Out-Null
py -3.12 -m venv (Join-Path $work '.venv')
if ($LASTEXITCODE) { throw 'Converter environment creation failed' }
$py = Join-Path $work '.venv\Scripts\python.exe'
$hf = Join-Path $work '.venv\Scripts\hf.exe'
& $py -m pip install -r (Join-Path $src 'requirements\requirements-convert_hf_to_gguf.txt')
if ($LASTEXITCODE) { throw 'Converter dependency install failed' }
$incoming = Join-Path $PWD "models\incoming\$id"
if (Test-Path -LiteralPath $incoming) { throw 'Use a fresh source snapshot directory' }
& $hf download Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 --local-dir $incoming
if ($LASTEXITCODE) { throw 'Checkpoint download failed' }
$base = Join-Path $work "$id-BF16.gguf"
& $py (Join-Path $src 'convert_hf_to_gguf.py') $incoming --outfile $base --outtype bf16
if ($LASTEXITCODE) { throw 'GGUF conversion failed' }
~~~

### 3. Quantize and serve a candidate

Use the verified `llama-quantize.exe` installed by `studio.py download-runtime`. Try Q5_K_M against the BF16 baseline, then compare Q4_K_M from the **same BF16 file** if you need lower memory use. Do not quantize a Q5 file again to make Q4.

~~~powershell
$release = Join-Path $env:LOCALAPPDATA 'SymonStudio\runtime\b12909'
$quant = Join-Path $release 'llama-quantize.exe'
$server = Join-Path $release 'llama-server.exe'
$id = 'qwen25-05b-7ae5576'
$work = Join-Path $PWD "models\work\$id"
$base = Join-Path $work "$id-BF16.gguf"
if (!(Test-Path -LiteralPath $base)) { throw 'Finish the conversion in step 2 before quantizing.' }
if (!(Test-Path -LiteralPath $quant) -or !(Test-Path -LiteralPath $server)) {
    throw 'Run studio.py download-runtime to install the pinned quantizer and server.'
}
$q5 = Join-Path $work "$id-Q5_K_M.gguf"
& $quant $base $q5 Q5_K_M
if ($LASTEXITCODE) { throw 'Quantization failed' }
Get-FileHash -LiteralPath $base,$q5,$quant -Algorithm SHA256
# Compare an artifact to an approved hash with scripts/models/Test-ModelArtifact.ps1.
& $server --model $q5 --alias $id --host 127.0.0.1 --port 8093 --ctx-size 4096 --n-gpu-layers 999 --jinja
~~~

In another PowerShell, verify listing and a completion:

~~~powershell
(Invoke-RestMethod 'http://127.0.0.1:8093/v1/models').data | Select-Object id
$body = @{
    model = 'qwen25-05b-7ae5576'
    messages = @(@{role='user'; content='What is 7 times 8? Reply with only the number.'})
    temperature = 0
    max_tokens = 128
} | ConvertTo-Json -Depth 5
(Invoke-RestMethod 'http://127.0.0.1:8093/v1/chat/completions' -Method Post -ContentType 'application/json' -Body $body).choices[0].message.content
~~~

Check actual GPU offload in the server log and VRAM in `nvidia-smi`; a good answer alone does not prove CUDA was used. Stop with Ctrl+C. Compare quality, first visible token, throughput, and peak VRAM at matched settings. Test the proper chat template, streaming, structured output and tool calling if the candidate needs them. Save hashes, the source revision, notices and evidence before promotion. **Studio's launcher accepts only reviewed hashes; the separate test server does not change Studio's model or bypass that check.** See [model onboarding](models/cards/MODEL-ONBOARDING.md) for the acceptance requirements. The branded 20B launch and the Windows source builds have previously passed; the Qwen recipe is a separate example and was not run end to end as part of this documentation update.

## Newer models, runtimes, and other paths

Use the [native runtime and UI reference](docs/native-runtime-reference.md) for llama.cpp, or the [practical Linux lab and source trace](docs/vllm-lab.md) for vLLM.

| Starting point | Choose this path |
| --- | --- |
| Existing trusted quantized GGUF | Verify publisher, revision, and hash; serve unchanged. The branded Symon 20B started this way. |
| Newer GGUF architecture or changed runtime | Use a separate pinned llama.cpp checkout and fresh CMake build. Verify architecture and chat-template support before converting, then rerun the same baseline on the old and new engine. |
| Native Safetensors on vLLM | Use a supported Linux GPU environment and a separate vLLM install. Serve a pinned local snapshot with `vllm serve /path/to/snapshot --host 127.0.0.1 --port 8093` and check `/v1/models` before sending a completion. Do not run the GGUF converter for this native path. See [vLLM GPU installation](https://docs.vllm.ai/en/stable/getting_started/installation/gpu/) and [supported models](https://docs.vllm.ai/en/stable/models/supported_models/). This is not Studio's native Windows launcher. |
| Native MXFP4, GPTQ, AWQ, FP8, or NVFP4 | Choose the engine that supports the exact checkpoint format and GPU. Do not treat the formats as interchangeable. |
| LoRA or multimodal | Keep the adapter or encoder/projector separate, pin its revision and compatible base, and test the intended workflow. Merge an adapter only deliberately and document it. |

Change one variable at a time. Preserve the known-good model and runtime until the candidate passes, then update the checksum and deployment profile together. Tracked cards and notices are under models/cards/. The other model folders hold local artifacts or work files; only their placement guides are tracked.

For CUDA upgrades, use a fresh environment and the pinned package list, then requalify a sample and inference build. On SYMON, the CUDA package caches live under the local-only toolchains/cuda/pkgs/ directory. The [workspace map](docs/windows-workspace.md) lists the cache paths and their use.

## Plugins and extensions

Studio's **Plugins** tab lists tools discovered from connectors. There is no separate drop-in plugin loader. Keep each extension type with the subsystem that owns it.

| Type | Location | How it is used |
| --- | --- | --- |
| MCP connector | [services/connectors/](services/connectors/README.md), with separate directories for [Conda/CUDA](services/connectors/conda/README.md), [Kalshi](services/connectors/kalshi/README.md), and [RavenCalc](services/connectors/ravencalc/README.md) | Start the connector separately, add it in Studio, and explicitly enable the tools you want. |
| Agent definitions, prompt templates and skills | [agents/](agents/placehere.md), [prompts/](prompts/placehere.md), and [skills/](skills/placehere.md) | Project assets, not installed plugins. The placement guides do not activate anything. |
| Model adapters | [models/adapters/](models/adapters/placehere.md), including [LoRA](models/adapters/lora/placehere.md) | Model artifacts, not MCP connectors. Placement alone does not load them. |

[web/](web/README.md), [runtime/](runtime/README.md), and [deploy/](deploy/README.md) contain the UI, inference integration, and platform launchers. These are not drop-in plugin folders. Add a new plugin category only when there is a real loader, a documented interface, and a testable example.

[VideoLAN](https://github.com/videolan/vlc/blob/master/README.md#source-code-sitemap) separates VLC modules from core and packaging. [vLLM](https://docs.vllm.ai/en/stable/design/plugin_system/) classifies plugins by their Python entry point group. [AUTOMATIC1111](https://github.com/AUTOMATIC1111/stable-diffusion-webui/wiki/Developing-extensions) gives each WebUI extension a directory with defined load hooks. Studio borrows the separation by responsibility, not the loaders.

## Connectors

RavenCalc is optional. Its example uses the separate [RavenCalc repository at the tested revision](https://github.com/SyMoNSaYsLLC/symoneural-ravencalc/tree/e15aebf99dff8328afc2aefff3351839f2211c0b). It is not part of the first-chat setup. Follow the connector guide for its API and key setup.

All first-party connector source is under [`services/connectors/`](services/connectors/README.md), beside the shared client. Open **Connectors**, add the connector, discover its tools, and explicitly enable the ones you want. Tools start disabled. In chat, check the tool status to confirm that a call ran.

| Connector | What it does | Where to start |
| --- | --- | --- |
| Symon Conda / CUDA | Reads the saved GPU/toolkit qualification evidence | [Setup and smoke test](services/connectors/conda/README.md) |
| Symon Kalshi | Read-only bridge with per-user OAuth | [Windows loopback setup](deploy/windows/kalshi/README.md). Discovery and anonymous 401 passed; signed-in account reads and public HTTPS are unverified. |
| Symon RavenCalc | Calls the local RavenCalc API for a first derivative | [Setup and example](services/connectors/ravencalc/README.md). The Studio client returned `3*x**2` for `x^3` against the real local API. |

The local Kalshi profile requires the launcher-generated public CA path in `SYMON_LOCAL_KALSHI_CA`. See the [runbook](deploy/LOCAL-BRANDED-STUDIO.md); do not disable TLS checks. Native Studio stores connector credentials using Windows DPAPI. Chat text and tool results are ordinary SQLite data kept under `%LOCALAPPDATA%\SymonStudio`, not in Git.

## Project map

See the [engineering standard](docs/engineering-standard.md) and [workstation tool manual](tools/README.md).

| Path | What belongs there |
| --- | --- |
| [`studio_app/`](studio_app/README.md), [`web/`](web/README.md) | FastAPI backend and browser UI. |
| [`runtime/`](runtime/README.md) | Model/runtime pins, launch, GPU checks, and Windows mode controls. |
| [`services/connectors/`](services/connectors/README.md) | Shared client and Conda, Kalshi, and RavenCalc code. |
| [`deploy/`](deploy/README.md) | Platform-specific launchers under `windows/` and container definitions. |
| [`models/cards/`](models/cards/README.md) | Model identity, provenance, and [new-model onboarding](models/cards/MODEL-ONBOARDING.md). |
| [`scripts/`](scripts/README.md) | Reusable project commands, including model hash verification. |
| [`tests/`](tests/README.md) | Project checks and [Windows acceptance results](tests/WINDOWS-ACCEPTANCE.md). |
| [`docs/`](docs/README.md) | [Local workspace map](docs/windows-workspace.md) and CUDA notes index. |

**Local only:** .venv/, build/, model weights and generated files, envs/, tools/, reports/, and toolchains/ are workstation paths. Git excludes generated files; the tracked tools index is an exception. On SYMON, src/ holds an independent upstream qualification checkout, not Studio source. The CUDA MHT archives under docs/ are also ignored.

### Agents, prompts, and adapters

[Agents](agents/placehere.md), [prompt templates](prompts/placehere.md) and [skills](skills/placehere.md) each have a defined home. [RAG prompts](prompts/rag/placehere.md) live under prompts, not in the retrieval store. [LoRA adapters](models/adapters/lora/placehere.md) live with model artifacts. These folders define placement, not runtime activation.

The local vLLM reference separates adapter implementation (vllm/lora), examples, tests and docs. Studio follows that ownership boundary without importing vLLM or putting adapter weights beside inference implementation.

## Checks and deployment

- **Studio API:** `127.0.0.1:8765` serves the UI, `/health`, `/v1/models`, and `POST /api/chat`. The native inference API listens separately at `127.0.0.1:8091/v1`. If startup fails, check for an existing Studio instance and confirm available VRAM with `nvidia-smi`.
- **Offline test:** `.\.venv\Scripts\python.exe -B -m unittest discover -s tests` from the Git root.
- **Compose:** an alternate path with a separate SyMoNeuRaL Linux runtime. Docker Desktop with WSL 2 GPU support must already work before trying `studio.py prepare-host` or `studio.py server`. Full Compose startup has not passed on this PC. Native and Compose share port 8765. Read the [deployment guide](deploy/README.md) before switching. `studio.py gaming` shuts down the owned Compose stack and restores the display layout. `studio.py restore-display` is display-only recovery.
- **Windows public deployment:** IIS is the selected target, not an installed or tested production deployment. Caddy is the tested loopback Kalshi proxy. The existing NGINX config is for the Linux container, not native Windows ingress.
- **Source and licensing:** [Source review](SOURCE-REVIEW.md) records upstream revisions and file-level attribution. See [license notes](LICENSES.md) before redistributing code or artifacts.

## Finish line

- **Running Studio:** It answered through the browser, the terminal confirmed CUDA offload, and Ctrl+C shut it down. You can stop here.
- **Changing code or onboarding a model:** The affected test passes, the documented command agrees with the code, and the report says what ran and what did not. Leave the known-good path available for rollback. No optional branch is required unless your change touches it.

[Return to the project map](#project-map) or [choose another path](#follow-the-project).
