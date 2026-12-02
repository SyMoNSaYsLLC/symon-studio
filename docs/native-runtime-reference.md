# Native runtime and UI references

Use the upstream code to understand an option, then test the behavior in isolation before changing Studio. The reference pin is llama.cpp `04586184cedb8802623b81e025355f4fa1b0050f`. The earlier Studio source provenance is in [source review](../SOURCE-REVIEW.md); the pinned llama.cpp checkout is a separate test input.

## Trace a Windows request

| Layer | Where to look | What it owns |
| --- | --- | --- |
| Browser | [web/](../web/README.md) | Chat, streaming UI, conversation navigation, connector status. |
| Studio backend | [api.py](../studio_app/api.py) and [chat.py](../studio_app/chat.py) | Receives `POST /api/chat`, prepares tool-enabled model requests, streams events and persists turns. |
| Engine launch | [launch.py](../runtime/launch.py) | Checks the model SHA and GPU evidence; starts and supervises the loopback child. |
| Native server | [server.cpp](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/tools/server/server.cpp), [server-chat.cpp](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/tools/server/server-chat.cpp) | Registers `/v1/chat/completions` and implements native chat handling. |
| Runtime and CUDA | [server-context.cpp](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/tools/server/server-context.cpp), [llama-model-loader.cpp](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/src/llama-model-loader.cpp), [ggml-cuda.cu](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/ggml/src/ggml-cuda/ggml-cuda.cu) | Context/decode work, model loading, and CUDA backend. |

## Options to carry forward

| Option | Current decision | What to verify before changing it |
| --- | --- | --- |
| Engine / build | Keep the pinned prebuilt b12909 for normal Windows use. Both same-source CUDA builds have comparison results; they are not the default. | Match the model hash, prompt and parameters. Record offload, correct replies, first visible token, tokens/sec, VRAM, and listener shutdown. |
| Context / concurrency | Keep the known-good 4096 context and one slot. SDK, tool schemas, and conversation turns consume context too. | Run a longer-prompt test before increasing context, and a separate two-request test before adding slots. Measure peak VRAM, truncation behavior and request isolation. |
| Streaming and tools | Keep Studio's backend in charge. Native engine takes OpenAI-style chat requests; Studio presents its own browser events, consent and tool results. | Check history reload, stopping a stream, a real permitted tool call, and a disabled tool staying disabled. |
| vLLM | Separate Linux lab for native checkpoints. No Windows production switch. | Run the same API checks and compare against the appropriate unchanged baseline. See [vLLM lab](vllm-lab.md). |

See [the lifecycle guide](../README.md#full-lifecycle-clone-build-convert-serve-verify) for the separate loopback candidate server and the recorded CUDA comparison (workstation-only: `../reports/cuda-qualification-20261202/QUALIFICATION.md`; not included in a clone) for the existing measurements. Keep changes to one option per comparison. Do not replace the active engine just because another binary starts.

## UI direction: the look and feel of llama.cpp / ChatGPT / Claude

Use them as experience references, not a claim that the three products share code. Keep Symon branding, Studio's own connector permissions, and its local-data boundary. Compare the practical flow:

- A clean chat opening, a centered conversation and a composer that stays easy to reach.
- Streaming that can be stopped, clear tool status, and readable Markdown/code.
- Saved conversations that are easy to find, with settings and connector controls out of the way until needed.

Use the standalone llama.cpp Web UI as the open-source comparison. Studio intentionally starts its engine with the upstream Web UI disabled; Studio's browser is separate. When reviewing a UI change, run the same prompt and tool flow in both and keep the behavior that makes the actual task easier. No UI files or runtime defaults were changed by this reference review.

<!-- repo-navigation -->
**Previous:** [runtime](../runtime/README.md) · **Next:** [verify behavior and shutdown](../tests/README.md) · [All routes](../README.md#follow-the-project)
