# Windows Kalshi integration acceptance

Tested December 2, 2026 on `S:\SymonStudio\src\symon-studio`, branch `integration/kalshi-mcp`, using the Studio and bridge revisions in the [handoff record](../services/connectors/kalshi/SOURCE.md). Studio and the bridge used separate Python 3.14 environments.

| Check | Observed on Windows |
| --- | --- |
| Native CUDA chat | Pinned Windows CUDA runtime `b12909` loaded `S:\SymonStudio\models\gpt-oss-20b-MXFP4.gguf`. RTX 5070 Ti, 25/25 layers, 4,096-token context. Studio UI returned HTTP 200. The Studio API streamed “Nine times eight is 72.” in seven text events followed by `done` under `symon-1.0-20b`. The saved reply matched. Studio and inference listened on IPv4 loopback ports 8765 and 8091. Both stopped after testing. |
| Regression suites | 10 Studio tests and all 16 upstream bridge tests passed. The bridge’s in-process tool tests use stubbed account data to check five read-only tools and per-user token selection. |
| Loopback Caddy and bridge | Caddy v2.11.9 and the integrated Windows Python service entry point ran as foreground test processes. The verifier used the production route list, canonical Host header, ephemeral loopback ports 55300 and 55301, and temporary keys and storage. Both discovery documents and the client document returned 200 with canonical HTTPS URLs. The direct bridge health check returned 200. |
| Anonymous account access | MCP initialize and calls to `get_balance`, `get_positions` and `get_fills` all returned 401 with the Bearer challenge, scoped resource metadata URL and `read::mcp_portfolio`. Every response body was empty. |
| OAuth routes | Discovery advertised scoped authorization, token, registration and revocation endpoints. An empty revocation request reached the OAuth handler and returned 401. An independent in-process check registered a temporary client (201) and followed an S256 authorization request to the bridge consent page (302 then 200). No user consent or upstream token exchange took place. |
| Route isolation and shutdown | Caddy returned 404 for nine excluded paths, including the site root, Studio, root-level OAuth, private health and an unknown subpath. Only the two expected loopback sockets were listening in the test processes. The sockets closed and disposable credentials were removed after testing. |

## Reproduce the local checks

With the two virtual environments set up, use the following commands. The GPU command runs until Ctrl+C. The bridge verifier uses the existing staged Caddy executable and needs no service registration.

```powershell
Set-Location 'S:\SymonStudio'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Push-Location services\connectors\kalshi
try { .\.venv\Scripts\python.exe -m unittest discover -s tests -v } finally { Pop-Location }
.\services\connectors\kalshi\.venv\Scripts\python.exe deploy\windows\kalshi\verify_local.py
$env:SYMON_MODEL_FILE = 'S:\SymonStudio\models\gpt-oss-20b-MXFP4.gguf'
.\.venv\Scripts\python.exe studio.py launch
```

Open [Studio on loopback](http://127.0.0.1:8765) and ask for a short reply. The `/health` endpoint reports the GPU evidence.

## Production acceptance

Service Control Manager had no `KalshiBridge` or `KalshiCaddy` registration. The test ran over local HTTP. Windows service startup under the proposed accounts, off-LAN TLS and a signed-in Claude account read remain pending. The original bridge checkout, staging and service state were preserved. [Service proposal and rollback](../deploy/windows/kalshi/README.md)

The reproduction commands above use the current platform-first repository paths. The original test ran before that directory move.
