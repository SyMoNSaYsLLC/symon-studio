# Symon CLI and health gateway

The Studio Windows CLI target carries the existing Symon 0.5.0 `health` command. Its build output stays under the chosen build directory. The Python gateway can report its own liveness or check a running Studio backend on the same machine.

## Build and run on Windows

Use an x64 MSVC toolchain with the Windows SDK and WinHTTP, CMake 3.20 or newer, and Studio's Python environment. The commands below were tested with CMake 4.4.4, Visual Studio 18 Community, MSVC 19.51.36260, Windows SDK 10.0.26100.0 and CPython 3.14.7 x64.

~~~powershell
Set-Location 'S:\SymonStudio'
cmake -S native/symon-cli -B build/task2-symon-cli -G 'Visual Studio 18 2026' -A x64
cmake --build build/task2-symon-cli --config Release --target symon
.\build\task2-symon-cli\Release\symon.exe --version
~~~

In one PowerShell window, choose a free TCP port such as 18792 and leave the gateway in the foreground.

~~~powershell
Set-Location 'S:\SymonStudio'
.\.venv\Scripts\python.exe -B -m services.gateway.gateway --port 18792
~~~

In a second PowerShell window, run the CLI from the same checkout.

~~~powershell
.\build\task2-symon-cli\Release\symon.exe health --base-url=http://127.0.0.1:18792 --timeout=2
~~~

Expected output and exit code 0.

~~~json
{"gateway":"symon-studio","status":"ok"}
~~~

## Check live Studio

Use a running Studio instance at `127.0.0.1:8765`. Follow the [Studio launch guide](../../README.md) for the pinned runtime, model, and `python studio.py launch` prerequisites. The gateway probe needs a ready HTTP backend and does not submit a generation request.

Stop any gateway already using port 18792 with Ctrl+C. Start the gateway with the Studio backend's port in the first window.

~~~powershell
.\.venv\Scripts\python.exe -B -m services.gateway.gateway --port 18792 --studio-port 8765
~~~

Run the same `symon.exe health` command in the second window. A ready backend produces exit code 0 and returns only the selected backend fields.

~~~json
{"gateway":"symon-studio","status":"ok","backend":{"status":"ready","model":"symon-1.0-20b"}}
~~~

If Studio is offline, unreachable, or returns a different health contract, the gateway sends HTTP 503 and the CLI exits 1. The CLI prints `{"gateway":"symon-studio","status":"degraded","backend":{"status":"unavailable"}}` as part of the error on stderr. The gateway uses a direct loopback request with a one-second socket timeout, a bounded JSON reply, and redirects disabled. The configured backend port must differ from the gateway port.

For rollback, press Ctrl+C in the gateway's window. Repeat the CLI command to verify a connection error on stderr and exit code 1. Omit `--studio-port` when restarting the gateway to restore its liveness-only response. An invalid CLI URL or timeout exits 2. A second gateway on the same occupied port exits 1.

## Route contract

| Request | Result |
| --- | --- |
| Direct `GET /health` to IPv4 loopback with `Host: 127.0.0.1:<port>` | JSON UTF-8, `Cache-Control: no-store`, connection close. HTTP 200 for gateway liveness or a ready configured Studio backend. HTTP 503 for an unavailable configured backend. |
| Other paths, including `/status` or `/health?...` | HTTP 404. |
| Other methods | HTTP 405 with `Allow: GET` for unsupported methods. |
| Foreign Host, Origin or cross-site request | HTTP 403. |
| Authorization, proxy authorization, Cookie, transfer encoding or a nonzero body | HTTP 400. |

The native CLI sends a bodyless GET with WinHTTP. The target accepts numeric loopback HTTP origins and disables proxies, redirects, cookies and automatic authentication. The existing `--base-url=...`, `--timeout=...`, `--max-retries=...` and `--json` forms are available. Defaults are `http://127.0.0.1:8000`, 120 seconds per network phase, and no retries. The source's `SYMON_REMOTE_API_URL`, `SYMON_REMOTE_TIMEOUT` and `SYMON_REMOTE_MAX_RETRIES` environment defaults yield to explicit options. Use the explicit loopback origin for the gateway you started.

The SymonAI run used the actual native binary and live Studio HTTP backend. Direct Studio `/health` and `/v1/models` matched the alias reported by the CLI. Stopping Studio produced the expected HTTP 503. Stopping the gateway produced the expected WinHTTP connection failure. The independent gateway-only run returned the original liveness response. On SYMON, the receipt is in the ignored local `reports/queue-evidence/task2/live-studio-cli-receipt.json`.

## Source and limits

- The original C++ CLI snapshot beside its sibling libraries declares 0.5.0. This target carries its entry point, parser, output and exit-code files, and isolates the original raw `GET /health` command. WinHTTP replaces the POSIX transport for this one command. The original tree's placeholder license notice is retained in [SOURCE-LICENSE.txt](SOURCE-LICENSE.txt).
- The gateway derives from `Create Gateway Server/gateway.py` in the OneDrive Studio source map and the iCloud candidate. Both copies normalize to SHA-256 `dc2c7abdd4e556f9a18dda20e4799f370b43aac7a2b96b0f039c5b5a649dce09`. The local slice keeps its `/health` response, uses exclusive binding on Windows, and calls Studio through its existing loopback JSON client when the operator supplies `--studio-port`. The gateway runs with Python's standard library.
- The original C++ gateway snapshot compiles an engine skeleton. Its route and upstream source files are placeholders and the engine has no TCP listener. The full C++ CLI also needs Windows adaptations across the POSIX HTTP client, process utilities, test harnesses, and RavenCalc. The original compiler probe is in the ignored local `reports/queue-evidence/task2/original-compiler-probe-receipt.json`.
- The first-party [Rust HTTP gateway at 8037786](https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Server/blob/803778655e3dd509ce97e1c1c7587c40362df109/backend/gateway/Cargo.toml) is the proprietary `symoneural-gateway` 0.1.0. Its Axum router serves `/healthz` for process liveness and forwards `/api` and `/v1` to the estate backend. It defaults to `127.0.0.1:8000` with upstream `127.0.0.1:8800`. Its shutdown code calls `tokio::signal::unix` without a Windows guard. The original CLI issues `GET /health`, so its Windows target uses the Studio gateway contract. [Rust router](https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Server/blob/803778655e3dd509ce97e1c1c7587c40362df109/backend/gateway/src/router.rs#L44) · [Rust shutdown](https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Server/blob/803778655e3dd509ce97e1c1c7587c40362df109/backend/gateway/src/main.rs#L96)
