# Attribution

- The Kalshi bridge, its tests, and adapted deployment files retain Garrett McDonald’s 2026 MIT license. The Studio proprietary license does not supersede that grant. [Bridge license](services/connectors/kalshi/legal/LICENSE) · [Imported revision and handoff files](services/connectors/kalshi/SOURCE.md)

- The supplied Studio application sources, SyMoNeuRaL website design and artwork belong to SymonSays LLC. The [proprietary licence](LICENSE) is reproduced from its Server repository. [Source review](SOURCE-REVIEW.md)
- The SymonSays runtime artifact is a fork of llama.cpp. The Server project's inventory classifies it as MIT. Its artifact and SHA-256 are recorded in the source review. The Windows comparison runtime comes directly from ggml-org. [llama.cpp MIT notice](runtime/llama-LICENSE.txt)
- The backend imports the official Model Context Protocol Python SDK. [SDK MIT notice](services/connectors/mcp-LICENSE.txt)
- OpenAI gpt-oss-20b weights and ggml-org's GGUF conversion retain upstream provenance. [Model card](models/cards/symon-1.0-20b.md) · [Apache 2.0 license](models/cards/LICENSE.txt) · [Upstream usage policy](models/cards/USAGE_POLICY.txt)
- Optional Studio images use the MIT-licensed `stable-diffusion.cpp` and GGML build, the MIT-CMU Pillow wheel, and the CreativeML Open RAIL++-M SDXL Base 1.0 checkpoint. The guide records the exact source, build pins, weights and notices. [Image sources and license](docs/windows-images.md#source-and-model)
- CUDA runtime libraries come from NVIDIA's official image or publisher-provided Windows runtime download. Docker, nginx, Debian, Python and pip dependencies retain their own licenses and package notices. The checkout contains build instructions and locked references. The resulting local image includes third-party software. [NVIDIA CUDA container terms](https://catalog.ngc.nvidia.com/orgs/nvidia/containers/cuda)
- Symon Blockchain MCP is a clean-room Python implementation of the Mempool API. The reference connector informed tool selection only. [Blockchain connector provenance](services/connectors/mempool/SOURCE.md)
