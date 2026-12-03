# Symon Blockchain MCP

Read Bitcoin mainnet data from public Mempool.space or your own Mempool instance. Both transports expose 32 one-shot REST tools and one bounded WebSocket tool. Studio gives GPT-OSS 20B the schemas of enabled tools and returns their results to the model. The operator chooses the upstream. The model supplies only Bitcoin data and sample limits.

This is an unofficial connector. Mempool.space and the Mempool project names identify the upstream service and software. SymonSays LLC maintains this implementation independently. [Source and attribution](SOURCE.md)

## Windows setup

Open PowerShell in your checkout or replace the first path below. Create the virtual environment on a fresh checkout. On an existing checkout use its Python 3.14 environment.

~~~powershell
Set-Location 'C:/path/to/symon-studio'
py -3.14 -m venv .venv
$python = (Resolve-Path '.venv/Scripts/python.exe').Path
$mcpDir = (Resolve-Path 'services/connectors/mempool').Path
& $python -m pip install -r "$mcpDir/requirements.txt"
~~~

Choose **one** backend in the shell that starts the server. An unset selection stops startup. These variables are read once per child process. Restart the child to change the selection.

**Public Mempool.space**

~~~powershell
$env:SYMON_MEMPOOL_BASE_URL = $null
$env:SYMON_MEMPOOL_BACKEND = 'public'
~~~

**Self-hosted Mempool**

~~~powershell
$env:SYMON_MEMPOOL_BACKEND = 'self_hosted'
$env:SYMON_MEMPOOL_BASE_URL = 'http://umbrel.local:3006/api'
~~~

Use the mainnet Mempool API URL for your Umbrel, MyNode or other installation, including any reverse-proxy path and the final `/api`. HTTP and HTTPS are supported. Keep credentials, query strings and fragments out of the URL. The first self-hosted read checks Bitcoin's genesis hash. The WebSocket uses the same authority and path prefix, switches to WS or WSS, and appends `/v1/ws`. A failed identity check, unreachable node, unavailable index or disabled pricing service produces a tool error. Only an explicit `public` selection contacts the built-in public endpoint.

## Connect locally

**Stdio.** Configure a local MCP host to launch the following child, passing the backend variables above. Its standard input and output carry MCP messages. There is no listening port or connector credential.

~~~powershell
& $python -B "$mcpDir/server.py"
~~~

[Local transport descriptor](connection-local.example.json) · [Optional Claude Desktop example](claude_desktop_config.example.json)

For Claude Desktop, copy the `symon-blockchain` entry into `mcpServers`. Replace **both** `C:/path/to/symon-studio` placeholders with literal absolute paths, including the drive letter. The example explicitly selects public access. For a self-hosted installation, set the entry's `env` to your self-hosted selection and base URL.

**Streamable HTTP.** Start the listener in a terminal with the selected backend. Connect a Streamable HTTP MCP client to `http://127.0.0.1:8768/mcp`. Press Ctrl+C in that terminal to stop it. The listener checks the exact Host and, when supplied, Origin. It ignores forwarded headers. The browser-facing Studio connector screen currently accepts HTTP only for its existing pinned loopback endpoints.

~~~powershell
& $python -B "$mcpDir/http_server.py"
~~~

## Planned Studio and hosted connections

| Connection | Required follow-up |
| --- | --- |
| Studio connector screen | Review registration of the exact `http://127.0.0.1:8768/mcp` URL in `services/connectors/client.py` for local credential-free HTTP. The stdio acceptance host below works independently of that registration. |
| Hosted endpoint | The [HTTPS example](connection-https.example.json) names the proposed `https://symoneural.com/blockchain/mcp`. A future gateway must authenticate Symon OAuth before forwarding this route to `http://127.0.0.1:8768/mcp` with the expected local authority. The connector's loopback listener has no bearer-token verifier. |
| Hosted sign-in | The OAuth resource must reject unauthorized requests and advertise protected-resource and authorization-server metadata. Studio's public client uses an authorization code with PKCE, refresh tokens, and `token_endpoint_auth_method="none"`. Hosted acceptance requires discovery, sign-in and a successful authorized tool call. |

## Data and limits

- **Blocks and transactions.** Look up headers, hashes, height, status, transactions, outspends and Merkle block proofs. Use lowercase 64-character hex IDs. Block transaction pages start at a multiple of 25. Transaction hex and Merkle block proofs come from text endpoints. Check `truncated` and `hex_chars` before using either as complete hex. Binary raw blocks are deferred.
- **Addresses.** Read summary statistics, confirmed and mempool transactions, and UTXOs. Address arguments accept Bitcoin mainnet Base58 and Bech32-family encodings.
- **Mining, fees and prices.** Read pool rankings and pool details, historical mining fees, projected mempool-block fees, recommended fee rates, difficulty adjustment and BTC exchange rates. Historical prices require a supported currency and a calendar date (UTC). Tool schemas enumerate the supported periods and currencies.
- **Mempool.** Read summary statistics, recent transactions or a count and head sample of transaction IDs. The ID sample contains at most eight entries and always omits at least one ID from a nonempty mempool. A single-transaction mempool therefore returns a count of one and an empty sample.
- **REST results.** Each snapshot has `source`, `data` and `truncated`. List responses also report their original `count`. Data is bounded to 4,200 rendered JSON characters and up to 16 entries per list. Each read has an eight-second caller deadline, a 16 MiB upstream response limit and a shared limit of three simultaneous requests per process. Oversized input and HTTP 429 produce errors. Reads use GET, with redirects and environment proxies disabled.
- **Live results.** `sample_stream` subscribes to one of `blocks`, `stats`, `mempool-blocks`, `track-address`, `track-tx`, `track-mempool-txids` or `track-rbf`. Only the address and transaction trackers take a symbol. Each socket observes 1–5 seconds after subscribing and returns up to 1–4 selected frames. A quiet window may return none. The server allows two concurrent sockets, inspects up to 24 messages and caps each at 1 MiB. Results include `source`, `stream`, `frames`, `truncated` and `continuous: false`. The socket closes after the sample.

The catalog contains Bitcoin reads only. Transaction submission, signing, wallet keys, PSBT, Accelerator and Lightning are outside its scope. [REST API](https://mempool.space/docs/api/rest) · [WebSocket API](https://mempool.space/docs/api/websocket)

## Verify

Run the offline suite first. It starts real MCP clients and child processes against loopback fixtures and checks DNS-rebinding protection, typed failures, fail-closed backend selection and bounded WebSocket behavior. Port 8768 must be free for the transport tests. The smoke command can also run on its own.

~~~powershell
& $python -B -m unittest discover -s "$mcpDir/tests" -v
& $python -B "$mcpDir/smoke.py"
~~~

Opt in to public traffic for live checks. The first command exercises tip height and recommended fees over both transports. The second also probes every REST route, including both block-list paths, and requires one live stats frame.

~~~powershell
& $python -B "$mcpDir/smoke.py" --public
& $python -B "$mcpDir/smoke.py" --public --all-paths --websocket
~~~

With your self-hosted base URL set, run the same tip and fee checks against that node. The smoke also verifies that an unreachable self-hosted instance returns an MCP error. A real Umbrel or MyNode was unavailable for this review. Public route checks and local fixture checks passed separately.

~~~powershell
& $python -B "$mcpDir/smoke.py" --self-hosted
~~~

### Studio model acceptance

Use a Windows GPU workstation with Studio's pinned runtime and verified model installed. Select the backend above, set `SYMON_MODEL_FILE` to your existing pinned GGUF and leave the Studio/model ports free. This opt-in command launches Studio's verified GPU runtime, uses a temporary Studio conversation store, discovers a fixed stdio child and enables only the two tools below. Studio's production chat loop sends both tool results back to GPT-OSS and must receive its final answer. The harness removes its temporary store and shuts down its own model. It exercises the chat engine independently of the browser's Add Connector screen.

~~~powershell
& $python -m pip install -r requirements.txt
$env:SYMON_MODEL_FILE = 'C:/path/to/models/symon-1.0-20b-MXFP4.gguf'
& $python -B "$mcpDir/tests/studio_acceptance.py" --run-live
~~~

| Date | Tool | Outcome |
| --- | --- | --- |
| 2026-12-03 | `get_block_tip_height` | Passed |
| 2026-12-03 | `sample_stream` | Passed |
