# Windows model profiles

The native Windows launcher reads the [profile manifest](../../runtime/model-profiles.json). A profile selects an artifact and serving policy. Symon uses the publishers' model files unchanged. The two `uncensored_` names identify local aliases. Model behavior depends on the upstream fine-tune, template and prompt.

| Profile | Artifact and role | Studio tools |
| --- | --- | --- |
| `symon-1.0-20b` | Default GPT-OSS MXFP4, 4,096-token context. Both previously reviewed files remain accepted. | User-enabled connectors |
| `uncensored_symon-1.0` | Dolphin 2.9.4 Llama 3.1 8B, Q4_K_S, 4,096 tokens | User-enabled tools with a current read-only annotation |
| `uncensored_symon-coder-1.0` | Dolphin 2.9.2 Qwen2 7B, Q4_K_M, 4,096 tokens. Coding candidate | Off |
| `qwen2.5-coder-7b-control` | Stock Qwen2.5-Coder-7B-Instruct, Q4_K_M, two GGUF shards, 4,096 tokens | Off |
| `symon-image-1.0` | SDXL Base 1.0, stable-diffusion.cpp CUDA. Supports text-to-image and image-to-image | Off |
| `symon-vision-1.0` | HuggingFaceTB SmolVLM-500M-Instruct, Q8_0 GGUF and F16 image projector. Reads one local PNG/JPEG per turn | Off |
| `symon-sigils-1.0` | Reserved for an SVG-to-watermarked-PNG workflow. Disabled pending source and fixture review | Off |

See the [vision setup, evaluation and both file pins](../../docs/windows-vision.md) for the image-to-text profile.

## Artifact pins

Sizes below are exact bytes. Optional files live under the model root at the relative paths in the manifest. The [default card](symon-1.0-20b.md) records the 20B source and branding metadata separately.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `gpt-oss-20b-MXFP4.gguf` | 12,109,566,624 | `27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901` |
| `symon-1.0-20b-MXFP4.gguf` | 12,109,566,784 | `aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9` |
| `dolphin-2.9.4-llama3.1-8b-Q4_K_S.gguf` | 4,692,681,504 | `3182cf635fcf985c6e449461248f8da31dd2c2b8a3b6aa01dfcaf4bf8f5be046` |
| `dolphin-2.9.2-qwen2-7b-Q4_K_M.gguf` | 4,683,071,200 | `a15b5db4df6be4f4bfb3632b2009147332ef4c57875527f246b4718cb0d3af1f` |
| `qwen2.5-coder-7b-instruct-q4_k_m-00001-of-00002.gguf` | 3,993,201,376 | `89f120544682078148c5a86117de9af3a65c339111262f2d3ff01d80d48b14be` |
| `qwen2.5-coder-7b-instruct-q4_k_m-00002-of-00002.gguf` | 689,872,288 | `0183b3c850cfa96c31082c3af0123115300d3f62798c4448fa8f57bd0eac05e0` |
| `sd_xl_base_1.0.safetensors` | 6,938,078,334 | `31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b` |

## Sources and notices

- **Default.** OpenAI GPT-OSS 20B and the ggml-org conversion retain Apache 2.0. Upstream revision `41e8a94d15d62070b36cf4553a0250717ecf46b8`. [Default provenance, notices and both pins](symon-1.0-20b.md)
- **Dolphin chat. Built with Llama.** Dolphin fine-tuned Meta Llama 3.1 8B. Bartowski published this GGUF at `f0e5fc14a4a7e12d8fbb9a12290b1bdc5988f6c7`. The fine-tune declares the Llama 3.1 Community License. Consult the agreement and acceptable use policy for use and redistribution, including required attribution and naming. [Quantized artifact](https://huggingface.co/bartowski/dolphin-2.9.4-llama3.1-8b-GGUF/tree/f0e5fc14a4a7e12d8fbb9a12290b1bdc5988f6c7) · [Fine-tune card](https://huggingface.co/dphn/dolphin-2.9.4-llama3.1-8b/blob/ca1f6d135846b84f8216f3737970fbd292ea68b3/README.md) · [Meta license](https://github.com/meta-llama/llama-models/blob/main/models/llama3_1/LICENSE) · [Acceptable use policy](https://github.com/meta-llama/llama-models/blob/main/models/llama3_1/USE_POLICY.md)
- **Dolphin coder.** Dolphin published the Qwen2 7B fine-tune and the GGUF at `07c2e4a7ddc7b1a2bfa9abade8bf574314523c91`. The fine-tune card declares Apache 2.0. [Pinned GGUF](https://huggingface.co/dphn/dolphin-2.9.2-qwen2-7b-gguf/tree/07c2e4a7ddc7b1a2bfa9abade8bf574314523c91) · [Fine-tune card](https://huggingface.co/dphn/dolphin-2.9.2-qwen2-7b/blob/c443c4eb5138ed746ac49ed98bf3c183dc5380ac/README.md)
- **Stock coder control.** Qwen published both shards at `13fb94bfda8c8cf22497dc57b78f391a9acb426a` under Apache 2.0. Pass shard one to llama.cpp after verifying both. [Publisher files](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/tree/13fb94bfda8c8cf22497dc57b78f391a9acb426a) · [License](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/blob/13fb94bfda8c8cf22497dc57b78f391a9acb426a/LICENSE)
- **Images.** Stability AI published SDXL Base 1.0 at `462165984030d82259a11f4367a4eed129e94a7b` with the CreativeML Open RAIL++-M license. The worker uses the existing stable-diffusion.cpp CUDA build. [Image source, license and worker pins](../../docs/windows-images.md#source-and-model)

## Dolphin chat template

The embedded Dolphin template renders role and content but omits function schemas. Studio supplies a [pinned ChatML template](../../runtime/templates/dolphin-chatml-tools.jinja) for this alias. With tools enabled it includes their schemas and formats structured calls and results for llama.cpp. Plain chat retains the embedded template's role markers and generation prompt. The default GPT-OSS and coder profiles retain their embedded templates. The local override has SHA-256 `ccbf56b1550d930bc4a068e25c086d8ccb2454e8afb635327fa19f537d5589bd`.

## Sigils source review

The earlier SyMoNeuRaL-Server implementation at `803778655e3dd509ce97e1c1c7587c40362df109` handles raster stickers. Its specification explicitly omits the visible watermark. The reviewed Studio sources did not contain a licensed SVG renderer with the required fixtures. Studio shows the reason in Models. There is no weight file to acquire. [Prior Sigils specification, §5.6](https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Server/blob/803778655e3dd509ce97e1c1c7587c40362df109/backend/sigils/docs/sigils-spec.md)

To enable Sigils, record the renderer revision and license, allowlist SVG elements and attributes, reject executable or external references, DTDs and entities, and render without shell or network access. Verify a known fixture, generated SVG and rejected invalid input. Inspect the resulting PNG for its visible watermark. Those checks are pending.

[Windows launch and acceptance](../../docs/windows-model-profiles.md)
