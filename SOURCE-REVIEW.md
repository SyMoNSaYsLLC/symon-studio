# Source review · 1 December 2026

The Windows revision started in the Studio bundle and uses the same private Studio repository. The four-source comparison preceded the Compose and display-controller changes. The release branch contains the selected files. The original bundle is the archive for the earlier Linux experiments.

| Source | Reviewed identity |
| --- | --- |
| Studio Quick Start Update Git bundle | `ba13de0ebe204cebf61faf496cae035a263f28e9`, parent `e3b11605bd881c0205a64b20be45581255ae6641` |
| OneDrive | `Symon Studio - Inference Connector and Launcher Source`. Loose files compared by SHA-256 with LF normalization against the bundle and iCloud receipt |
| iCloud | `Symon Studio/Ready for Production/Source Candidate 2026-12-01`. SHA-256 of `Source Receipt.json` = `79d031467a35e85ae88152e5612ccf038ddcad79c6df1415058160b2dcfc2339`. Its status says assembled, unexercised |
| Server | [SyMoNeuRaL-Server at 8037786](https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Server/tree/803778655e3dd509ce97e1c1c7587c40362df109). First-party classifications from `LICENSES.md`; proprietary terms in `LICENSE` |

## File decisions

| Component | Reuse and scope |
| --- | --- |
| Web UI | `frontend/site/pages/chat.html` (Git blob `448f5c6f192bb5ecacd8c656e8396c8fa5d1c7d1`) supplies the chat rail, turn rendering structure, composer and new-chat interaction. Studio adapts them to backend SQLite and streamed tool events. Original Drive `symoneural.css`, `mark-32.png`, `mark-64.png`, `art-fast.png`, `art-yours.png` ship byte-for-byte. Server counterpart paths are `frontend/site/css/symoneural.css`, `frontend/site/assets/brand/`, `frontend/site/assets/art/`. The separately supplied design backup controls the appearance. |
| API | Bundle `Create API/api.py` = OneDrive = iCloud, normalized SHA-256 `94a1fbb38dacddade09659ec15b625920c731c55b4b013cfdae68e0ce3692c57`. Adapt its local peer, host, origin, body and concurrency checks to the browser/API. Server `backend/chat/chat.py` depends on the larger rack, queue and application bus. |
| Gateway | Bundle `Create Local Server/server.py` = OneDrive = iCloud, `796756a6a07ed1449a695727b95c7191d4dca4ffa600ddbcfd9e4098ccb58cb2`. Retain the loopback and single-worker Uvicorn settings. All three `Create Gateway Server/gateway.py` copies (`dc2c7abdd4e556f9a18dda20e4799f370b43aac7a2b96b0f039c5b5a649dce09`) are status-only probes. The server's `backend/gateway/src/router.rs` belongs to its wider estate. Studio adds a project-only local web proxy. |
| Inference | Bundle/OneDrive `llama/launch.py` (`0b2f3039c8da270d137c67466b38213e82535c63a74a247ff40d56c5b2affab1`) and `llama/health.py` (`0419ab84a8f7080bc4f051466e74e6bc7634d760f3fa8f431e74ff2c997640f4`) supply GPU evidence parsing, checksum and fixed loopback probes. All three `Created Middleware/route.py` copies (`6e70c1fd4b03ead981a348304881862f839484aeb580897cb22273835fd77709`) implement a fixed nonstreaming route. Studio extends this boundary for tool calls and streaming. |
| Runtime | The default Compose image fetches the first-party ELF runtime from the [official artifact release](https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Runtime-Artifacts/releases/tag/llm-engine-619b918f). Server `ops/manifests/llm-engine.json` pins the tarball SHA-256 `54a124a7c6b968b1f9f0938edcc6f218fdd83da9f646dba0b333e5b09d3a7afa` and binary `619b918f3f0ac3629c1270320460893627fb8c78d0d4cb22f08e827380d0f35a`. The downloaded archive matched. The binary requires Linux and the CUDA library links cuBLAS and CUDA runtime major 13. The manifest records no reproducible source revision. The standalone upstream Windows build is an explicit comparison path. |
| Launcher | The iCloud/OneDrive `Created Symon Studio/run_stack.py` supervises subprocesses, with optional public MCP configuration (iCloud receipt `09c25802667e477bd5f5b576b491eabcd5f69641292673166022dbe202d5a7d9`). Its subprocess/service topology does not manage Docker projects or Windows outputs. The new controller owns those operations. The native comparison launcher reuses the bundle's CUDA selection and startup gates. |
| MCP client | Bundle `Created MCP Server/check_local.py` (`2c336cbf081023dc989a2984750cd0c49d45bcab7b56c968f7c6aef4dd22b805`) checks a local service. Bundle/OneDrive/iCloud `Created MCP Server/server.py` and Server `backend/studio/lib/mcp_server.py` are server implementations. The remote client uses the MIT-licensed MCP Python SDK 1.30.0 and Studio-owned permission and credential handling. |
| Model | Server `ops/manifests/llm-chat-model.json` identifies a 7B Qwen artifact. `models/docs/OPENAI-GPT-OSS-MIGRATION.md` identifies a separate 13,792,638,592-byte `symon-openai-20b.gguf` conversion (13,792,638,624 after its metadata rename). Neither proves the checksum of a file named `symon-gpt-20b-MXFP4.gguf`. The verified public GGUF pin is in the model card. A pre-existing byte-identical file may be mounted directly. |

## Custody and notices

This private checkout is for the owner's requested Studio project. First-party assets retain SymonSays LLC attribution and the supplied proprietary software licence. The [model card](models/cards/symon-1.0-20b.md) carries the upstream model notices. The first-party runtime bundle, NVIDIA libraries, Python wheels and base images are fetched from their respective publishers at setup/build time. No binaries, unrelated code trees, training assets or connector server are vendored. The iCloud receipt identifies the selected application files as Studio project source. Its third-party reference trees are outside this release.

The [Symon Blockchain MCP source review](services/connectors/mempool/SOURCE.md) records the Bitcoin API documentation, tool-selection reference revision and licensing discrepancy for the independent Python connector.
