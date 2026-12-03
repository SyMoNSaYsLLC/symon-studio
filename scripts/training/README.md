# Symon LoRA development lab

This lab trains a small, separate adapter on Qwen's Apache-2.0 Qwen2.5-0.5B-Instruct checkpoint. The `symon-lora-lab` alias selects the adapter for evaluation. Studio's production model files keep their original bytes. The development environment is independent of Studio's Python 3.14 installation.

## What the adapter learns

The [first-party routing fixture](routing-fixture.json) teaches two arbitrary labels used only by the lab. “Draw a picture” requests should yield `amber`. “Write some text” requests should yield `teal`. There are 12 training prompts and six disjoint held-out prompts. Samples contain no customer text, credentials, or material imported from external services.

The trainer checks the publisher revision and hashes for the base weights, license, configs and tokenizer. It freezes base parameters, optimizes rank-8 LoRA updates to attention Q and V projections, and masks prompt tokens out of the training loss. The same held-out split is scored before training, after training, after loading the adapter into a new model instance, and through an inference server after export. Each GGUF comparison runs base then adapter with identical generation settings.

To run your own experiment, supply `--data` with the same JSON shape and licensed examples. Declare its intended use, rights and success criteria first. Keep a separate, untouched final test set for promotion decisions. The lab's small evaluation is a pipeline and transfer test. Broader model quality needs representative data and regression checks for the tasks you intend to serve.

## Reproduce on Windows

Use a normal-user PowerShell in the unsynced Studio checkout. The commands require an installed `uv`, the pinned b12909 Studio runtime and roughly 5 GB free for the environment, native base and conversion. Use a fresh run name. Existing model or receipt files are preserved.

~~~powershell
uv venv --python 3.12 envs\lora-training-312
$trainer = (Resolve-Path '.\envs\lora-training-312\Scripts\python.exe').Path
uv pip install --python $trainer --torch-backend cpu -r scripts\training\requirements-cpu-windows.lock
$base = Join-Path $PWD 'models\incoming\qwen25-05b-7ae5576'
$rev = '7ae557604adf67be50417f59c2c2f167def9a775'
# Skip acquisition if the complete pinned snapshot already exists.
& .\envs\lora-training-312\Scripts\hf.exe download Qwen/Qwen2.5-0.5B-Instruct --revision $rev --local-dir $base --include LICENSE README.md config.json generation_config.json merges.txt model.safetensors tokenizer.json tokenizer_config.json vocab.json
$env:HF_HUB_OFFLINE = '1'
$run = 'routing-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$adapter = Join-Path $PWD "models\adapters\lora\$run"
& $trainer -B -m scripts.training.fit --base $base --run $run --device cpu --threads 4 --steps 48
if ($LASTEXITCODE) { throw 'Training or its held-out evaluation failed. Inspect the run directory.' }
~~~

The pin for `model.safetensors` is `fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe` (988,097,824 bytes). [Full file pins](base.py) · [Qwen model card and license](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775)

Use the same reviewed llama.cpp source checkout as the [Windows build guide](../../README.md#full-lifecycle-clone-build-convert-serve-verify). If missing, fetch that source to the ignored `src` directory. The exporter checks HEAD and the conversion source tree before invoking either converter.

~~~powershell
$src = Join-Path $PWD 'src\llama-cuda-qualification-04586184'
if (!(Test-Path -LiteralPath $src)) {
    git clone https://github.com/ggml-org/llama.cpp.git $src
    if ($LASTEXITCODE) { throw 'Could not clone the converter.' }
    git -C $src checkout --detach 04586184cedb8802623b81e025355f4fa1b0050f
}
& $trainer -B -m scripts.training.export --base $base --adapter $adapter --llama $src
if ($LASTEXITCODE) { throw 'GGUF conversion failed. Inspect the conversion output.' }
$studio = (Resolve-Path '.\.venv\Scripts\python.exe').Path
& $studio -B -m scripts.training.check_gguf --adapter $adapter --device cpu
~~~

For RTX acceptance, stop your own GPU workload first. Run `& $studio -B -m scripts.training.check_gguf --adapter $adapter --device cuda`. The test starts the base and adapted server one at a time on `127.0.0.1:8094`, checks listener ownership and advertised alias, and stops each owned process. The adapted case requires the runtime's evidence that LoRA tensors loaded. CUDA qualification also requires all layers, model, KV and compute buffers on the RTX. Use `--receipt` with a fresh path for a repeat run. Explicit `fit --device cuda` requires a separate CUDA-enabled PyTorch environment with BF16 support. The Windows optimizer qualification below used CPU. The measured CUDA runs loaded those same pre-trained base and adapter weights for inference.

## Recorded Windows results, 2026-12-03

| Stage | Baseline | Adapted |
| --- | ---: | ---: |
| Native PyTorch, exact held-out matches | 0/6 | 5/6 |
| Native PyTorch, mean answer loss per example | 6.27531 | 0.67832 |
| Fresh PEFT reload | — | 5/6, loss 0.67832 |
| b12909 F16 GGUF, CPU serving | 0/6 | 5/6 |
| b12909 F16 GGUF, RTX 5070 Ti serving | 0/6 | 5/6 |

CPU float32 training updated 540,672 parameters in 48 optimizer steps, seed 42, four CPU threads, 20.093 seconds for the optimizer loop. A second training run produced byte-identical adapter weights and identical evaluation scores. Both CUDA server runs offloaded 25/25 layers. The adapter missed the held-out lighthouse limerick. On three unrelated exact-match instruction controls the CPU base scored 1/3 and the adapter scored 0/3. The general-chat retention gate failed. The alias stays in the routing lab. The native checker records the routing and retention gates separately and returns the routing gate as its exit status. Machine-local receipts live in `models/adapters/lora/symon-routing-20261203/`. `qualification.json` records training and reloading. `gguf/conversion.json`, `gguf/serving-cpu-gates.json` and `gguf/serving-cuda.json` contain the conversions and per-request results. The table records the artifact hashes from this run.

| Artifact | SHA-256 |
| --- | --- |
| First-party fixture | `b08a783ec19dd15e6b258195041b3612920c7447d6c0a71064ca2c2e8b970805` |
| PEFT adapter Safetensors | `89f4f81baf9985ac1061bd0e42c23e75328408a44e3ee93e17fcdc296e0b7019` |
| Converted base F16 GGUF | `2bc15e7f3b8ab6322786718e351d6a8c85e9a3b55f4baaedbeee9cdf97d13c97` |
| Converted adapter F16 GGUF | `4ed47f261e6c80749703b5a625afff8940a8ad941c75a17b24ee43df45bd2fec` |

## Use the same adapter on Linux vLLM

For SYMON's Debian Trixie WSL2 installation, follow the [Windows Studio and WSL2 vLLM lab procedure](../../docs/vllm-lab.md#qualify-the-wsl2-qwen-and-lora-lab). It uses the existing checkout's read-only inputs, private Debian compiler and CPython headers, static PEFT adapter, independent held-out evaluations and process-owned CUDA measurements. The optional lab binds its engine to `127.0.0.1:18191` and Windows Studio to `127.0.0.1:18766`.

On December 3, 2026 the WSL2 CUDA lab repeated the same six-example split through vLLM. The original Qwen base scored **0/6** and the pinned PEFT adapter scored **5/6**. The separate instruction controls scored **1/3** and **0/3** respectively. Windows Edge also streamed and reloaded a correct base-model turn. This run used the existing weights; the two vLLM aliases shared one loaded engine. [Latency, allocator readings and receipts](../../docs/vllm-lab.md#recorded-wsl2-run-2026-12-03)

### Separate native Linux host

On a separate Linux x86_64 host with an NVIDIA GPU, use the native Safetensors base and PEFT adapter directory. Transfer the validated files and checksums to that host. Keep the adapter folder's original `adapter_config.json` and `adapter_model.safetensors` together. This recipe pins the official vLLM 0.34.0 wheel (Python 3.11–3.14, glibc 2.28+). Follow its installation requirements for the NVIDIA driver and CUDA libraries. [Published wheel metadata](https://pypi.org/project/vllm/0.34.0/#files) · [GPU installation](https://docs.vllm.ai/en/stable/getting_started/installation/gpu/) · [Upstream static LoRA serving](https://github.com/vllm-project/vllm/blob/v0.34.0/docs/features/lora.md)

~~~bash
uv venv --python 3.12 "$HOME/.venvs/symon-vllm"
source "$HOME/.venvs/symon-vllm/bin/activate"
uv pip install 'https://files.pythonhosted.org/packages/0b/2c/55f3b76ceadbfc6d515f16b1c17e2e69136c8e54d47be2a94b9f7326f9bb/vllm-0.34.0-cp38-abi3-manylinux_2_28_x86_64.whl#sha256=79ca4b3cd74aec08c4bf476bdf0cb15735b605ae5368526a2faae1e30f044ca2'
export HF_HUB_OFFLINE=1
unset VLLM_ALLOW_RUNTIME_LORA_UPDATING
BASE=/absolute/path/to/qwen25-05b-7ae5576
ADAPTER=/absolute/path/to/qualified-adapter
python -c 'import sys; from pathlib import Path; from scripts.training.base import verify_base; from scripts.training.export import verified_adapter; verify_base(Path(sys.argv[1])); verified_adapter(Path(sys.argv[2]))' "$BASE" "$ADAPTER"
vllm serve "$BASE" --served-model-name symon-qwen-lab \
    --host 127.0.0.1 --port 8091 --max-model-len 512 --max-num-seqs 1 \
    --enable-lora --max-loras 1 --max-lora-rank 8 --lora-modules "symon-lora-lab=$ADAPTER"
~~~

In another shell at the Studio checkout, use `python -m scripts.training.eval_api --alias symon-qwen-lab --port 8091` and `python -m scripts.training.eval_api --alias symon-lora-lab --port 8091`. Each command reports actual scores over loopback. Compare them and inspect the server's device evidence before promoting a runtime. Stop this foreground server with Ctrl+C.

## Third-party notices

Symon owns the fixture and orchestration. Qwen supplied the base weights. The PEFT library and Transformers retain their authors' Apache-2.0 notices. The converter and model server come from the MIT-licensed llama.cpp project. The optional vLLM backend retains its upstream Apache-2.0 license. No SDK, wheels, base weights or trained weights are distributed in this repository. [PEFT](https://github.com/huggingface/peft/blob/v0.18.1/LICENSE) · [Transformers](https://github.com/huggingface/transformers/blob/v4.57.6/LICENSE) · [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/LICENSE) · [vLLM](https://github.com/vllm-project/vllm/blob/v0.34.0/LICENSE)
