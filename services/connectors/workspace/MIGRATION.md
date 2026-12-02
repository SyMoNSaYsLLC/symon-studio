# symonconf migration

`symonconf` is Studio's first-party CLI for approved workspace status and reads. The local stdio MCP server adapts the same workspace operations. The native `symon` CLI and loopback gateway serve backend health. Desktop Commander still covers the broader workflows listed below.

## Verified local health slice

The Windows CLI target and the separate Python gateway share the existing `GET /health` contract. The [build and launcher guide](../../../native/symon-cli/README.md) records the native command, exact contract and source lineage. The [local symonconf adapter](README.md) uses stdio for MCP. On Windows, the native CLI, PowerShell launcher and a local MCP SDK client checked the same loopback gateway. On SYMON, the ignored local `reports/queue-handoff.md` records what ran and the result with the gateway stopped.

## Source candidates

| Source | What was verified | Next check |
| --- | --- | --- |
| C++ symon-cli | CMake declares symon-cli 0.5.0 and installs the symon executable. It references four sibling libraries: symon-capabilities, symon-agent, symon-ravencalc, symon-streamer. The parent snapshot lists them. | Recover a complete versioned source tree and match it to the compiled CLI. Check Windows platform code and MSVC flags before porting. |
| C++ symon-gateway | The same source snapshot lists CMake, source, headers, tests, and a build directory. | Match its revision and protocol to the CLI. Start here before adapting a different gateway. |
| [Rust HTTP gateway](https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Server/tree/803778655e3dd509ce97e1c1c7587c40362df109/backend/gateway) | Git tree contains Cargo.lock and Axum gateway source. The checked-in README describes inference/API forwarding. It is distinct from the licensing gateway. | Compare only the pieces needed for the CLI; do not assume it has workstation access or is interchangeable with the C++ gateway. |

The OneDrive gateway copies were visible by name but could not be read by the provider. No OneDrive source was imported.

## First acceptance gate

1. Record the authoritative source revision, build inputs, and the hash or receipt for Garrett's compiled CLI and gateway. Do not substitute new stubs for missing source.
2. Rebuild or inspect the existing CLI locally. Start with version and help; identify an existing read-only status operation and its gateway route.
3. Start only the matching gateway on loopback in a disposable test configuration. Prove that the CLI can perform that one operation, that it fails without permission when appropriate, and that both processes stop cleanly.
4. Keep CLI output usable without a model. Add MCP as a thin adapter to explicitly approved operations only after the CLI/gateway contract passes.
5. Desktop Commander stays installed and unchanged until an agreed replacement workflow is proven. No public address, workstation shell access, file edits, or remote enrollment is part of this gate.

The gate above applies to a future replacement. The verified local slice covers status and bounded reads of explicitly approved files. Desktop Commander still handles command execution, discovery, writes, file management, and remote sessions.
