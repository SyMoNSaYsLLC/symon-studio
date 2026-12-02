# Studio connectors

This is the home for the Studio MCP client and first-party connectors. Each connector owns its tools, tests and setup notes. Windows-specific launchers stay under deploy/windows/.

| Location | Responsibility |
| --- | --- |
| [client.py](client.py) | Validate endpoints, initialize Streamable HTTP sessions, discover tools, enforce enabled tools, manage OAuth, and call the selected tool. |
| [mcp-LICENSE.txt](mcp-LICENSE.txt) | Client dependency notice. |
| [conda/](conda/README.md) | CUDA/Conda tools, local stdio entry point, loopback HTTP adapter, and separate web-development adapter. |
| [ravencalc/](ravencalc/README.md) | Reference connector backed by the RavenCalc API. |
| [kalshi/](kalshi/README.md) | Kalshi's read-only bridge and per-user OAuth. |
| deploy/windows/cuda/ and deploy/windows/kalshi/ | Windows launchers for each local MCP. |
| web/ | Browser pages for Chat, Connectors, Plugins, and Agents status. |
| studio_app/api.py | Browser-facing connector setup and test routes. |
| studio_app/store.py | Local database. Never commit saved settings, tokens, or chats. |

## RavenCalc: working connector example

1. Start RavenCalc on 127.0.0.1:8000 in standalone mode. For a new checkout, see the [RavenCalc app setup](https://github.com/SyMoNSaYsLLC/symoneural-ravencalc#run-it).
2. In PowerShell, run the commands below. Paste the same RavenCalc API key when prompted (PowerShell 7). It stays in this process and its child, not in the Studio form or shell history.

   ~~~powershell
   Set-Location 'S:\SymonStudio'
   $env:RAVENCALC_API_KEY = Read-Host 'RavenCalc API key' -MaskInput
   try { & .\deploy\windows\ravencalc\start-local.ps1 }
   finally { Remove-Item Env:RAVENCALC_API_KEY -ErrorAction SilentlyContinue }
   ~~~

3. In Studio, choose **Add connector > Symon RavenCalc**, leave the bearer token blank, discover tools, and enable ravencalc_differentiate.
4. Ask: "Use RavenCalc to differentiate x^3 and show the steps." The expected tool result is 3*x**2 plus the power-rule step. Check the tool status to confirm it was called.

[Open the actual connector source](ravencalc/server.py). The Windows launcher starts that same source; there is no duplicate implementation. Studio's client was tested against the real local RavenCalc API. A browser chat was not part of that test.

## What the Studio client accepts

- **Remote MCP:** HTTPS Streamable HTTP URL with no URL credentials, query, or fragment. Discovery and auth are handled by the Studio backend, not a direct browser GET.
- **Local Symon Conda:** Exactly http://127.0.0.1:8766/mcp. This is one of two allowed plaintext endpoints. It accepts no bearer credentials or OAuth, and the client does not follow redirects.
- **Local Symon RavenCalc:** Exactly http://127.0.0.1:8767/mcp, without a Studio token or OAuth. See the [reference connector](ravencalc/README.md) for setup and its read-only derivative tool.
- **Local Symon Kalshi acceptance:** Exactly https://127.0.0.1:8787/mcp/kalshi. Set SYMON_LOCAL_KALSHI_CA in the Studio process to the public CA path printed by the Kalshi launcher for that run. Only that loopback endpoint gets this trust configuration. Do not disable TLS checks or add the development CA to system trust. The acceptance profile verifies discovery and the anonymous challenge but does not permit an upstream signed-in account read.

## Discovery, consent, and testing

The browser uses Studio's Add connector form. The backend performs MCP initialize, paged tools/list, tools/call and session teardown via the MCP SDK. OAuth setup runs in the background and displays a sign-in link when available. The SDK verifies OAuth state. The local Windows store encrypts tokens and client registration data with DPAPI; the Compose deployment uses its separate key. Tokens are not persisted by the browser.

Discovered tools start disabled. An enabled tool can be advertised to the model, and Studio checks permission again before calling it. The dedicated CUDA report test is available only for the exact local endpoint and only after explicitly enabling get_cuda_qualification_report. It returns a bounded, structured evidence report without changing the ordinary chat tool response limits.

Plugins displays the discovered/approved tool inventory; it does not duplicate or install MCP servers. Agents currently displays runtime status, not a separately connected agent runner.

See the [local Windows runbook](../../deploy/LOCAL-BRANDED-STUDIO.md) for the actual launch and browser test commands. Keep server-specific changes with the matching package under services/ and keep transport changes and regression tests with the Studio client.

<!-- repo-navigation -->
**Previous:** [project map](../../README.md#project-map) · **Next:** [verify tools through the Windows runbook](../../deploy/LOCAL-BRANDED-STUDIO.md) · [All routes](../../README.md#follow-the-project)
