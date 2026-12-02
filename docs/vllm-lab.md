# vLLM practical lab: trace one real request

This is a separate Linux GPU lab, not a replacement for Windows Studio. SYMON's WSL check reported no installed distro and virtualization unavailable. Use the existing Debian boot after confirming its NVIDIA driver and GPU work. No Windows features, firmware, or running services were changed.

## Use the directory map while the service runs

These paths were present in the local vllm-main source archive. It has no Git metadata, so its version is unverified. Use it to read source, not to install or pin the lab. Cross-check the installed release before relying on a particular line or implementation.

| What you observe | Where to read |
| --- | --- |
| The serve command starts | `pyproject.toml` registers the CLI. `vllm/entrypoints/cli/serve.py` hands it to `vllm/entrypoints/launchers/api_server/entry.py`. |
| The API receives a chat request | `vllm/entrypoints/openai/chat_completion/api_router.py` accepts it; `serving.py` in the same folder prepares it and calls the engine. |
| The engine generates a reply | `vllm/v1/engine/async_llm.py` exposes generate. `vllm/v1/core/sched/scheduler.py` handles scheduling. |
| Weights and GPU work | `vllm/model_executor/model_loader/default_loader.py` loads weights; `vllm/model_executor/models/registry.py` maps architectures. `vllm/v1/worker/gpu/model_runner.py` is the GPU runner path in this archive. |

## Run on Debian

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

**Status:** Windows preflight and source navigation completed. Debian installation, live vLLM API, GPU utilization, and Studio integration have not been tested. This lab leaves the Windows runtime and connectors alone.

<!-- repo-navigation -->
**Previous:** [developer lifecycle](../README.md#full-lifecycle-clone-build-convert-serve-verify) · **Next:** [record what passed](../tests/README.md) · [All routes](../README.md#follow-the-project)
