# Kalshi Bridge

This directory is the working directory for the bridge. Use its own `.venv` for dependencies and unit tests. Studio and inference run independently. [Windows setup and loopback acceptance](../../../deploy/windows/kalshi/README.md) · [Source revision and license](SOURCE.md)

One account-enabled Python FastMCP connector for the Claude app at
`https://symoneural.com/mcp/kalshi`. It uses Streamable HTTP, per-user Kalshi OAuth,
and Kalshi's hosted MCP endpoint. Each user signs in on Kalshi and grants
`read::mcp_portfolio`. The bridge holds each Kalshi access and refresh token in
encrypted server storage. Claude receives only a bridge-issued token.

The connector exposes five read-only tools: `search_markets`, `get_market`,
`get_balance`, `get_positions`, and `get_fills`. Market and account calls use the
same connector. The server has no shared Kalshi API key or shared connector token.
It cannot place or cancel orders.

[Deployment and Claude setup](bridge/README.md) · [Current tools](guides/API_TOOLS.md)
· [Kalshi's official MCP guide](https://docs.kalshi.com/getting_started/mcp)

The older `bridge/kalshi/` signed REST and WebSocket helpers remain in the repo
for reference and existing tests. They are not imported by the OAuth server or
exposed as MCP tools.

## Explicit connection selection

The [local entry](connection-local.example.json) launches the same tool implementation as an owned stdio child. The [HTTPS entry](connection-https.example.json) always uses Streamable HTTP with OAuth. The configured URL selects that mode even on SYMON or with a loopback hostname. An invalid entry or failed connection ends the check with a nonzero exit.

Run this from the Studio checkout root for the local transport check.

~~~powershell
$kalshi = 'S:\SymonStudio\services\connectors\kalshi'
& "$kalshi\.venv\Scripts\python.exe" -I -B "$kalshi\bridge\connect.py" "$kalshi\connection-local.example.json"
~~~

For a desktop client that launches local stdio servers, use this command and argument list in its local entry.

~~~json
{
  "command": "S:\\SymonStudio\\services\\connectors\\kalshi\\.venv\\Scripts\\python.exe",
  "args": ["-I", "-B", "S:\\SymonStudio\\services\\connectors\\kalshi\\bridge\\stdio.py"]
}
~~~

Local stdio serves anonymous market search and market lookup through Kalshi's public MCP resource. Account tools stay locked until there is a supported, listener-free delegated sign-in for the desktop client. Kalshi advertises authorization code and refresh grants; its current metadata does not advertise device authorization. The bridge's configured HTTPS callback belongs to the remote deployment. A local signed-in read remains pending. [Kalshi connection guide](https://docs.kalshi.com/getting_started/mcp#connection-help)

Once the public HTTPS deployment is available, use the HTTPS example as the launcher's configuration to test that connection. Append `--check-account` to report the success of a balance-tool call without printing balances or tokens. The HTTPS check can open the OAuth consent browser. Live acceptance for the canonical client, user isolation, and disconnect remains separate from local transport verification.
