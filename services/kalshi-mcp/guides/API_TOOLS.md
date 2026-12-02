# Active Kalshi MCP tools

[Home](../README.md) / [Guides](README.md) / API tools

One OAuth connector exposes these read-only tools. Every call goes to Kalshi's
hosted MCP resource at `https://api.elections.kalshi.com/mcp` using the current
user's Kalshi token. The token is never sent to another Kalshi API host or to
Claude.

| Tool | What it reads |
| --- | --- |
| `search_markets` | Prediction-market candidates for a query |
| `get_market` | A market's prices, status, and rules |
| `get_balance` | The signed-in user's balance |
| `get_positions` | The signed-in user's positions |
| `get_fills` | The signed-in user's recent fills |

Kalshi requires the `read::mcp_portfolio` OAuth scope for account reads. The
bridge requires sign-in for the whole connector and forwards no trade actions.
See [Kalshi's MCP tool list](https://docs.kalshi.com/getting_started/mcp#available-tools).

The pre-OAuth signed REST adapter, WebSocket examples, and endpoint catalog are
still in `bridge/kalshi/` for reference. They are not imported by the running
OAuth connector and are not exposed as MCP tools. The [order-group example](ORDER_GROUPS.md)
is an offline reference; it does not send orders.
