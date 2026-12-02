# Deploy the Kalshi OAuth connector

[Home](../README.md) / Bridge

The only MCP URL is `https://symoneural.com/mcp/kalshi`. This is a Python 3.11+
FastMCP Streamable HTTP server. It proxies five read-only tools to Kalshi's
official [hosted MCP endpoint](https://docs.kalshi.com/getting_started/mcp),
using each user's own OAuth token for that endpoint. It has no Kalshi API key,
private signing key, Anthropic key, or shared connector token.

## 1. Install and test on Windows

Start in `services/connectors/kalshi`. Install the bridge dependencies in its own virtual environment. The Windows runbook covers the service entry point, protected secret and storage paths, exact Caddy routes and a loopback acceptance check. The bridge also exposes `/mcp/kalshi/healthz` on its private listener. The public proposal routes the MCP endpoint and OAuth paths only. [Windows setup and cutover proposal](../../../../deploy/windows/kalshi/README.md)

## 2. Kalshi OAuth client and consent

Kalshi's authorization-server metadata advertises Client ID Metadata Documents
(CIMD), not automatic dynamic client registration. The bridge publishes its
public client document at `https://symoneural.com/mcp/kalshi/client.json`; that
URL is its client ID. The document declares the exact callback
`https://symoneural.com/mcp/kalshi/auth/callback` and portfolio-read scope.
FastMCP uses PKCE and its own consent page before redirecting to Kalshi.

Kalshi may still require you to approve this app or register it manually. If
Kalshi rejects the CIMD client, register this exact client ID and callback with
Kalshi, request `read::mcp_portfolio`, and supply any registration instructions
Kalshi provides. A Kalshi API key is not an OAuth client secret. The user who
connects must review Kalshi's consent screen and select **Authorize**; the
bridge cannot complete that sign-in on the user's behalf.

## 3. Add the connector in Claude

In the Claude app open **Customize → Connectors → Add custom connector**. Name
it **Kalshi Bridge** and paste `https://symoneural.com/mcp/kalshi`. Continue,
choose **Sign in now** or **Sign in when needed**, and leave request headers
empty. Follow the browser to Kalshi, sign in to the primary account, review
the requested **Read portfolio** permission, and authorize. Enable **Kalshi
Bridge** in a chat.

Ask Claude to search for one market and inspect its ticker, then read your
balance. In the tool activity, check for `search_markets`, `get_market`, and
`get_balance`. Positions and fills use the same Kalshi sign-in. No Claude Code,
local Desktop configuration, or Anthropic API key is required.

## Local tests

```bash
.venv/bin/python -m pip install -r tests/requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

The unit tests use fake user tokens and no live Kalshi account. They verify
OAuth discovery, client registration, denial of unauthenticated account
requests, and routing each tool call with the current user's token.
