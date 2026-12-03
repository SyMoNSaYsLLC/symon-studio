# vLLM practical lab: trace one real request

This is a separate Linux GPU lab, not a replacement for Windows Studio. SYMON has a dedicated Debian 13.5 Trixie WSL2 distribution on the S: drive. It uses the Windows NVIDIA driver. The physical Debian installation remains separate. The [hybrid runbook](windows-wsl-hybrid.md) records the first-party GGUF engine qualification.

## Use the directory map while the service runs

These paths were present in the local vllm-main source archive. It has no Git metadata, so its version is unverified. Use it to read source, not to install or pin the lab. Cross-check the installed release before relying on a particular line or implementation.

| What you observe | Where to read |
| --- | --- |
| The serve command starts | `pyproject.toml` registers the CLI. `vllm/entrypoints/cli/serve.py` hands it to `vllm/entrypoints/launchers/api_server/entry.py`. |
| The API receives a chat request | `vllm/entrypoints/openai/chat_completion/api_router.py` accepts it; `serving.py` in the same folder prepares it and calls the engine. |
| The engine generates a reply | `vllm/v1/engine/async_llm.py` exposes generate. `vllm/v1/core/sched/scheduler.py` handles scheduling. |
| Weights and GPU work | `vllm/model_executor/model_loader/default_loader.py` loads weights; `vllm/model_executor/models/registry.py` maps architectures. `vllm/v1/worker/gpu/model_runner.py` is the GPU runner path in this archive. |

## Qualify the WSL2 Qwen and LoRA lab

The WSL lab uses vLLM 0.34.0, the existing Qwen2.5-0.5B-Instruct Safetensors checkpoint and its static Symon PEFT adapter. The [first-party hybrid launcher](windows-wsl-hybrid.md) handles the 20B GGUF, vision projector and GGUF adapter. Run each backend on its own.

In an ordinary Debian Trixie shell, enter the mounted checkout. On SYMON use `cd /mnt/s/SymonStudio`. The worker verifies the checkpoint and adapter under the existing ignored `models/` directory. The installed Windows driver supplies CUDA and the Linux wheel supplies PyTorch's CUDA userspace. [Model and adapter pins](../scripts/training/README.md) · [NVIDIA WSL support](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

For a new environment with `uv` and Debian Python 3.13, install the published wheel. SYMON already has this environment. Installation resolves binary dependencies from PyPI and needs network and disk space.

~~~sh
lab="$HOME/.local/share/SymonStudio/vllm-0.34.0"
mkdir -p "$lab"
uv venv --python /usr/bin/python3 "$lab/venv"
uv pip install --python "$lab/venv/bin/python" --only-binary :all: \
  'https://files.pythonhosted.org/packages/0b/2c/55f3b76ceadbfc6d515f16b1c17e2e69136c8e54d47be2a94b9f7326f9bb/vllm-0.34.0-cp38-abi3-manylinux_2_28_x86_64.whl#sha256=79ca4b3cd74aec08c4bf476bdf0cb15735b605ae5368526a2faae1e30f044ca2'
uv pip check --python "$lab/venv/bin/python"
~~~

Triton compiles a Python extension at startup. It needs a C/C++ compiler, glibc development files and matching Python headers. On a fresh minimal Debian image, the following command uses Debian's authenticated APT indexes, extracts development packages under the user's lab directory, records package hashes, and compiles and loads a test extension. SYMON already has the private compiler.

~~~sh
python3 -B -m scripts.training.stage_debian_compiler
~~~

Stop your existing Studio inference session before starting the optional lab. Run the foreground server from Debian. It uses BF16, a 512-token context, one slot, rank-8 static LoRA, eager execution, Triton attention and a 0.35 GPU memory fraction. Hugging Face stays offline.

~~~sh
sh scripts/training/vllm_wsl.sh
~~~

In a second Debian shell at the same checkout, score both aliases against the held-out prompts and instruction controls. For a fresh load, restart the engine and repeat.

~~~sh
python3 -B -m scripts.training.eval_api --port 18191 --alias symon-qwen-lab
python3 -B -m scripts.training.eval_api --port 18191 --alias symon-lora-lab
~~~

From Windows PowerShell at the checkout, launch Windows Studio using the attested WSL worker. The alternate alias `symon-lora-lab` selects the routing adapter. The two lab profiles have chat tools off. Each run uses its own new chat database.

~~~powershell
$run = Join-Path $env:LOCALAPPDATA ('SymonStudio\vllm-runs\lab-' + (Get-Date -Format yyyyMMdd-HHmmss))
.\.venv\Scripts\python.exe -B -m runtime.vllm_studio symon-qwen-lab --distro SymonDebianLab --run-dir $run
~~~

### Windows Studio with the WSL2 model worker

Open `http://127.0.0.1:18766/` in Windows Edge. Windows Studio sends chat requests through Microsoft's localhost forwarder to the Debian vLLM server at `127.0.0.1:18191`. Before serving the UI it verifies the listener, pinned vLLM version, selected alias and a real completion. [Debian launcher](../scripts/training/vllm_wsl.sh) · [Windows attach](../runtime/vllm_studio.py)

The Debian model worker answers a fresh challenge over its private Unix socket with live PyTorch CUDA allocator bytes. Studio checks kernel-reported peer credentials, process ancestry, cgroup, start times, model and adapter hashes, and the sole loopback listener on port 18191. Whole-device VRAM in `nvidia-smi` includes other allocations. Ctrl+C in the Windows terminal stops Studio. Ctrl+C in the Debian server terminal stops vLLM and releases its allocations. [Model worker](../runtime/vllm_worker.py) · [Allocator and ownership checks](../runtime/vllm_wsl_probe.py)

For the Edge check, use a Windows Studio Python environment with Playwright and Edge installed. In a second Windows PowerShell at the checkout, set `$run` to the running session's directory and choose a new receipt under `reports`. The test streams an arithmetic answer, reopens the saved chat and confirms the new row in the disposable store.

~~~powershell
.\.venv\Scripts\python.exe -B -m tests.live_vllm_browser --distro SymonDebianLab --run-dir $run --evidence .\reports\vllm-edge.json
~~~

## Recorded WSL2 run, 2026-12-03

Debian 13.5 Trixie on WSL2 kernel 6.18.58.1 ran vLLM 0.34.0, PyTorch 2.14.0 (CUDA 13.0), Python 3.13.5, and the Windows 621.47 driver on the RTX 5070 Ti. The model loaded from the existing Qwen2.5-0.5B BF16 Safetensors with its static PEFT adapter. Both aliases shared one loaded engine; the direct evaluations ran in sequence with temperature 0. Windows Edge streamed the correct arithmetic result in 14 text deltas through Windows Studio, saved the conversation, and reloaded the same answer. The base-model browser test and two direct API scores were verified independently.

| Test | Base | Static Symon routing adapter |
| --- | ---: | ---: |
| Held-out routing, exact answer and stop | 0/6 | 5/6 |
| Separate instruction controls | 1/3 | 0/3 |
| Direct arithmetic stream, answer | 56 | 56 |
| Time to first text, ms | 96.79 | 107.69 |
| End-to-end tokens/s, three completion tokens including stop | 18.93 | 14.83 |

These two short streams measured request latency. Their three-token totals are too small to estimate sustained generation throughput. The routing adapter remains a lab profile because instruction retention fell. Only the base alias was exercised through Edge in this vLLM run. The original Qwen base, adapter and tokenizer hashes were verified before loading; this run did not retrain or convert weights.

Whole-device VRAM was 888 MiB before launch, 6,703 MiB after load and 888 MiB after shutdown. The authenticated CUDA worker reported 992.01 MiB through PyTorch's allocator. Sampling at 300 ms recorded a maximum of 6,703 MiB and 14% GPU utilization. The selected attention backend was Triton; optional FlashInfer and DeepGEMM kernels were unavailable. The Windows and guest TCP tables showed both private ports closed after teardown. Evidence on SYMON lives in `reports/wsl-live-20261203-postboot/vllm-run-1/`, including `vllm.raw.log`, `gpu.csv`, `receipt.json`, `edge.json`, and `final-cleanup.json`.

### Fresh engine and adapter reload

A second launch used the foreground script committed at `757fec4` with the corrected TCP preflight. The API and CUDA worker both had new process start times. Checkpoint, adapter and fixture hashes matched run 1. The base again scored **0/6** and the adapter **5/6** on held-out routing. The instruction controls again scored **1/3** and **0/3**. Windows Edge streamed the correct base answer in 14 text deltas and reloaded the saved turn from a new chat store.

On the repeat, time to first text was 95.84 ms for the base and 103.31 ms for the adapter. Both direct arithmetic streams returned `56`. With three completion tokens each, end-to-end rates were 19.47 and 15.17 tokens/s. Board memory was 869 MiB before launch, 6,669 MiB after load, 6,687 MiB at sampled peak and 873 MiB after shutdown. The worker allocator again reported 992.01 MiB. Both owned processes exited and ports 18191 and 18766 closed in Windows and Debian. The repeat receipts use the same filenames in the sibling `vllm-run-2/` directory.

## Standalone Linux experiment on a new host

1. Run `nvidia-smi` and confirm the RTX 5070 Ti is visible. Set up a separate Linux vLLM environment using the [official GPU installation guide](https://docs.vllm.ai/en/stable/getting_started/installation/gpu/). Record the vLLM, PyTorch and CUDA versions. A package that imports is not proof of a functioning GPU backend.
2. Start with the pinned small [Qwen native snapshot](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775) to prove the path. Use the native snapshot, not the GGUF produced in the Windows exercise. Use a Linux-local model directory and a shell with the installed `vllm` and Hugging Face CLI on PATH.

~~~bash
mkdir -p "$HOME/symon-vllm/models" "$HOME/symon-vllm/reports"
model="$HOME/symon-vllm/models/qwen25-05b-7ae5576"
hf download Qwen/Qwen2.5-0.5B-Instruct \
  --revision 7ae557604adf67be50417f59c2c2f167def9a775 --local-dir "$model"
set -o pipefail
vllm serve "$model" --host 127.0.0.1 --port 8093 \
  --served-model-name qwen25-05b-lab --max-model-len 2048 \
  2>&1 | tee "$HOME/symon-vllm/reports/qwen25-05b-build-and-serve.log"
~~~

3. In a second Linux shell, check the model ID and a concrete reply:

~~~bash
curl --fail --silent --show-error http://127.0.0.1:8093/v1/models
curl --fail --silent --show-error http://127.0.0.1:8093/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen25-05b-lab","messages":[{"role":"user","content":"What is 2 plus 2? Reply only with the number."}],"temperature":0,"max_tokens":64}'
~~~

Expect content `4`. Repeat with `"stream":true` and `curl --no-buffer` to see the streamed reply. Watch GPU memory in a separate terminal, confirm the startup log selected CUDA, and stop the foreground server with Ctrl+C. Save the model revision, API output, logs and GPU samples together. A reply without GPU evidence does not qualify the run.

Once the small native model passes, repeat with a pinned `openai/gpt-oss-20b` snapshot only if the installed vLLM release supports its format on the target and weights, KV cache and runtime buffers fit. Test every new model against the same prompts before proposing integration. [vLLM supported models](https://docs.vllm.ai/en/stable/models/supported_models/).

## Optional native Linux Studio and vLLM on port 8091

Use the [pinned training and serving procedure](../scripts/training/README.md) to start vLLM 0.34.0 on Linux at `127.0.0.1:8091` with the aliases `symon-qwen-lab` and `symon-lora-lab`. Use a separate terminal and Studio environment for the UI. At the checkout root:

~~~bash
python3.14 -m venv .venv-studio-linux
source .venv-studio-linux/bin/activate
python -m pip install -r requirements.lock psutil==7.2.2
python -m runtime.vllm_studio symon-lora-lab
~~~

Open Studio at `http://127.0.0.1:8765/`. The attach command verifies sole loopback ownership by the same OS user, checks the version and advertised alias, requests a real completion, and requires positive NVIDIA memory allocation from that process or its children. It reports actual allocated MiB. Per-process memory reporting must be available in `nvidia-smi`. A WSL guest with incomplete NVML process metrics can fail this check. Ctrl+C stops Studio. The separately launched vLLM process stays under its original terminal's control. These small lab aliases run with chat tools disabled and store chats under `$XDG_DATA_HOME/SymonStudio` or `~/.local/share/SymonStudio`. Signed-in Linux connector storage uses the provisioned Fernet key at `/run/secrets/connector_key` as in Compose.

**Verification scope.** The Linux lab uses a pinned vLLM 0.34.0 wheel in a guest-local environment and the existing Qwen Safetensors base and PEFT adapter. The host controller additionally requires attributable device memory from the vLLM process tree. WSL's available NVML metrics vary by driver. [NVIDIA's WSL limitations](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

<!-- repo-navigation -->
**Previous:** [developer lifecycle](../README.md#full-lifecycle-clone-build-convert-serve-verify) · **Next:** [record what passed](../tests/README.md) · [All routes](../README.md#follow-the-project)
