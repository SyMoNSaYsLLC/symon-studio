# symon-1.0-20b

Symon Studio uses this name as its local UI and API alias for OpenAI's gpt-oss-20b. OpenAI trained the base weights. The original acceptance baseline served the ggml-org MXFP4 GGUF unchanged. The optional Symon-branded GGUF changes display metadata only. SyMoNSaYsLLC did not train, fine-tune, merge, convert or modify these weights.

- **Upstream weights and model card**: [openai/gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b/tree/6cee5e81ee83917806bbde320786a8fb61efebee), primary revision recorded in the conversion repository's [.src_sha](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/blob/41e8a94d15d62070b36cf4553a0250717ecf46b8/.src_sha).
- **Artifact**: [ggml-org/gpt-oss-20b-GGUF](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/tree/41e8a94d15d62070b36cf4553a0250717ecf46b8), revision `41e8a94d15d62070b36cf4553a0250717ecf46b8`. [Download gpt-oss-20b-MXFP4.gguf](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/resolve/41e8a94d15d62070b36cf4553a0250717ecf46b8/gpt-oss-20b-MXFP4.gguf).
- **Integrity**: 12,109,566,624 bytes, SHA-256 `27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901`.
- **License**: Apache License, Version 2.0. The upstream [license](LICENSE.txt) and [usage policy](USAGE_POLICY.txt) accompany this card. Retain upstream attribution and license notices when redistributing model material.
- **Serving**: the first-party SyMoNeuRaL CUDA engine in Compose, or pinned upstream Windows llama.cpp in explicit comparison mode with the GGUF's embedded chat template, OpenAI-style tool definitions and tool-role responses. The checkout contains source and model metadata. The launcher downloads weights separately into local per-user storage.

## Branded Windows artifact

The local file `symon-1.0-20b-MXFP4.gguf` modifies only general.name, general.basename, and general.description. Its 459 tensors, architecture, tokenizer, quantization and chat template are unchanged. SHA-256: aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9. Use SYMON_MODEL_FILE to select this artifact explicitly. The original is retained for rollback. All upstream attribution and applicable notices still apply.
