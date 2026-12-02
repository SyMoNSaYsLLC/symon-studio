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
