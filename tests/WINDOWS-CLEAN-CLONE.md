# Windows clean-clone acceptance

December 2, 2026. Native Windows x64; CPython 3.14.7; RTX 5070 Ti with the existing Windows NVIDIA driver.

## Inputs and scope

- A new clone of the private GitHub repository at integration base `bc97683fb6d4f09cf2f526f66df9841d39bb1c7f`; a separate checkout for this release candidate.
- New Python environments and separate per-user Studio state. The first pass used no installed Studio environment, runtime cache, model, chat database, connectors, or files from the existing workstation project.
- Fresh dependency download from the pinned requirements, Windows CUDA runtime `b12909`, and publisher MXFP4 GGUF verification. The model was 12,109,566,624 bytes with SHA-256 `27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901`.

## Results

| Gate | Result |
| --- | --- |
| GitHub clone and fresh runtime/model downloads | Passed on the integration base. |
| Candidate dependencies | Fresh venv, pinned install, and `pip check` passed. |
| Candidate Git and documentation | Staged whitespace checks and relative Markdown file links passed in the isolated checkout. |
| Studio unit tests | 10 passed on the candidate. |
| Native Studio launch | Both the integration base and the candidate used the launcher entry point. The candidate used the freshly downloaded, verified artifacts above and a separate chat store. |
| First chat | HTML returned HTTP 200, the local API listed `symon-1.0-20b`, and the Studio NDJSON response to the arithmetic prompt produced `56` and terminal `done`. The saved transcript returned the same answer. |
| GPU and shutdown | Both runs confirmed 25/25 layers on RTX 5070 Ti at 4,096-token context. The controlled test shutdown closed ports 8765 and 8091. |

The test controlled server shutdown programmatically. It exercised the real HTTP app, not a manual browser click-through. It was a clean Studio install on an existing Windows machine, not a factory-reset Windows or GPU-driver installation. It did not rerun the optional source-build and conversion recipes, Compose, or live account connectors. The downloaded weights are the upstream GGUF served under the Studio alias, not the separately branded GGUF.
