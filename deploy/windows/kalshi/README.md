# Kalshi bridge on Windows

The Python bridge, Studio and inference run as separate processes. The bridge’s Windows entry point binds IPv4 loopback. Studio connects through its [existing MCP client](../../../services/connectors/README.md).

## Local verification

From the S: checkout, create a separate Python environment for the bridge and run the foreground check.

~~~powershell
Set-Location 'S:\SymonStudio'
py -3.14 -m venv services\connectors\kalshi\.venv
.\services\connectors\kalshi\.venv\Scripts\python.exe -m pip install -r services\connectors\kalshi\requirements.txt -r services\connectors\kalshi\tests\requirements.txt
.\services\connectors\kalshi\.venv\Scripts\python.exe deploy\windows\kalshi\verify_local.py
~~~

The verifier uses temporary loopback listeners, disposable internal keys and an isolated OAuth store. It exercises the same route file as the proposed service, with `symoneural.com` as the TLS hostname and the temporary CA trusted by the verifier client. Its simulated provider consent allows the real bridge to complete OAuth and stream MCP initialization, tool listing and a synthetic read through Caddy. The verifier confirms anonymous account-call rejection, other-path isolation and listener cleanup. The staged binary is `C:\ProgramData\KalshiBridge\bin\caddy.exe`.

This host used Caddy v2.11.9 (executable SHA-256 `2622e239c79df700b0eb92cbd950d1edee365e155a7859f358f0e55f002df591`). The proposed wrappers use the staged WinSW v2.14.2 x64 executable at `C:\ProgramData\KalshiBridge\staging\WinSW-x64.exe`. The XML uses the account and logging settings for that version. [WinSW v2.14.2 service configuration](https://github.com/winsw/winsw/blob/v2.14.2/doc/xmlConfigFile.md) · [WinSW logging](https://github.com/winsw/winsw/blob/v2.14.2/doc/loggingAndErrorReporting.md)

## Proposed service cutover

| Service | Account | Working directory | Executable |
| --- | --- | --- | --- |
| `KalshiBridge` | `NT SERVICE\KalshiBridge` | `C:\ProgramData\KalshiBridge\studio-release\services\connectors\kalshi` | `.venv\Scripts\python.exe -E -s -B -m bridge.windows_service` |
| `KalshiCaddy` | `NT SERVICE\KalshiCaddy` | `C:\ProgramData\KalshiBridge` | `bin\caddy.exe run` with `studio-release\deploy\windows\kalshi\Caddyfile` |

Both WinSW descriptors specify manual start. On the acceptance host Authenticated Users have Modify access to the S: checkout. For Windows service use, stage the reviewed release into a fresh administrator-owned directory and create its venv with administrator-owned machine Python. Restrict write access to administrators for the service executables, config, release, venv and base Python, including their parent directories. Grant each service read/execute access to its own deployment files. This release directory preserves the earlier `C:\ProgramData\KalshiBridge\app` candidate path. [Windows virtual accounts](https://learn.microsoft.com/en-us/windows/win32/api/winsvc/nf-winsvc-createservicew)

1. Inventory existing service accounts, executable/wrapper paths, working directories, dependencies, start modes, DACLs and running state. Preserve protected copies of the current XML, binaries, configs and active site config. Identify the owners of any existing HTTP(S) listeners.
2. Present the service diff and rollback, and obtain approval before installing, repointing or starting services. Match each approved WinSW wrapper basename to its XML, for example `KalshiBridgeService.exe` and `KalshiBridgeService.xml`. Verify its installed account and working path before starting it.
3. In `C:\ProgramData\KalshiBridge\secrets\oauth.json`, provision exactly three string fields. Generate `jwt_signing_key` with `secrets.token_urlsafe(48)` and `storage_key` with `Fernet.generate_key().decode("ascii")` directly into the protected file. Set `store_path` to `C:\ProgramData\KalshiBridge\oauth-store`. Reuse the keys with their encrypted store across upgrades. Grant the bridge read access to the secret and Modify on its store; exclude Caddy and desktop users from both. Grant Caddy Modify only on its separate `caddy-data` certificate directory. Back up the internal keys and encrypted store together.
4. After approval, start the bridge, verify only `127.0.0.1:8787` listens and check `http://127.0.0.1:8787/mcp/kalshi/healthz` locally. Inference and Studio keep their own loopback listeners.

## Proposed public routes

The shared [route file](routes.caddy) forwards exactly the MCP endpoint, client document, authorization, token, registration, revocation, consent and callback paths, and the two scoped discovery documents. The loopback bridge serves its health probe directly. The [standalone Caddyfile](Caddyfile) returns 404 for unrelated HTTPS paths. The service configs suppress request and proxy error logs that could contain OAuth query strings, headers or account data.

The standalone proposal uses HTTPS on TCP 443 with HTTP/1.1 and HTTP/2 and requests its certificate via TLS-ALPN-01. HTTP redirects and the HTTP-01 challenge are disabled. [Caddy TLS issuer](https://caddyserver.com/docs/caddyfile/directives/tls) · [HTTP protocol options](https://caddyserver.com/docs/caddyfile/options#protocols)

The standalone config needs a dedicated HTTPS listener. Where an existing website owns HTTPS, inspect the active config and propose adding only the connector handler before its fallback. Caddy and the bridge must share the same host and network namespace for this loopback upstream. Match the log-skip directive to the installed Caddy version and review access and error logging throughout the existing ingress chain. Validate the complete site config, show the exact diff and rollback, and obtain separate approval before any public reload.

After ingress approval, verify both discovery endpoints and anonymous portfolio 401 responses from outside the LAN with normal certificate validation. In Claude, open Customize → Connectors → Add custom connector and enter `https://symoneural.com/mcp/kalshi`. Choose Sign in now and Register automatically, with fixed request headers empty. Claude's dynamic registration is with this bridge. Kalshi's upstream client is the canonical client metadata document. The user signs in on Kalshi and approves `read::mcp_portfolio`. Exercise one `get_market` and one `get_balance`, recording only the date, tool name and outcome. [Claude custom connectors](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)

Verify both registered Windows services and owned listeners from a second terminal after the starting terminal closes. The descriptors specify Manual start and declare no custom recovery actions. For an approved running instance, stop `KalshiCaddy` first, followed by `KalshiBridge`. The bridge health probe stays on its private loopback listener.

## Rollback

Restore the saved site config and ingress state first, or close only the dedicated listener introduced by the cutover. Then stop the integrated bridge, restore the saved wrapper config, account, path and start mode, and restart only the services that were originally running. For an original state without a service, remove only that new registration. Preserve the source checkout and OAuth state. Restore the corresponding keys and encrypted store from their protected backup if the deployment changed state.
