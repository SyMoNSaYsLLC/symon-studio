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
FastMCP uses PKCE and issues the consent form shown as **Symon Kalshi Bridge**.
For Claude's published identity, the page shows `claude.ai` as the verified
callback domain. **Allow access** opens the Kalshi authorization flow.
**Cancel** returns to the requesting app with an access-denied response. Any
Kalshi sign-in and final permission review happens on Kalshi's own site.

The page uses Studio's colors and system font stack, plus a byte-identical copy
of `web/assets/mark-64.png`. Its CSS, script and mark are bundled with the
bridge so the existing consent route serves the whole page. The SDK continues
to issue and validate the form, consent cookie, scope and redirects.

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

## Continue sign-in in a browser

If Claude already shows **Connected**, use the existing **SyMoNeuRaL Kalshi**
entry. For a first connection, open `claude.ai` on a computer using the same
Claude account and workspace. Select **Connect** on the existing entry under
**Plugins → Your plugins**, choose **Allow access**, and approve the portfolio
permission on Kalshi. The bridge handles the return to Claude automatically.
Then check **+ → Connectors** for that account in the Claude mobile app.

On iPhone and Android, **Allow access** opens a Symon handoff page with the
original Kalshi authorization URL. On iPhone, select **Copy Kalshi sign-in
link** and paste it into the address bar of the same browser tab. Android
offers **Open Kalshi sign-in**.

- **iPhone browser.** Open `claude.ai` in a browser with an address bar. After
  **Allow access**, copy the Kalshi link, paste it into that tab's address bar,
  and tap **Go**. Apple documents direct navigation for Safari. If Claude's
  sign-in window has no address bar, start in a full browser or use desktop web.
- **Android Chrome, Edge, or Samsung Internet.** If Android opens Kalshi, open
  **Settings → Apps → Kalshi → Open by default** (or **Set as default**) and
  turn off **Open supported links**. Start sign-in from the existing connector
  on `claude.ai` in the browser. In Firefox for Android, **Settings → Advanced →
  Open links in apps → Never** also controls Firefox-owned navigation.

Kalshi publishes one OAuth authorization endpoint at `kalshi.com/oauth/authorize`.
Apple's association matches `/oauth/*`, and Google's Digital Asset Links service
reports Kalshi's Android app as linked to the apex domain. The bridge's callback
requires the same browser storage that approved the form. Begin a new attempt in
the browser you intend to use and keep the authorization URL in that browser.

After consent, Symon exchanges the Kalshi authorization code and stores the
user's Kalshi access and refresh tokens encrypted on the server. Claude gets
its own bridge token. The connector uses `read::mcp_portfolio` on Kalshi's
hosted MCP API. The five tools advertise `readOnlyHint: true`. Claude controls
whether it presents an additional tool-approval prompt.

The bridge validates the signed Claude token against the original encrypted
OAuth grant, including expiry and portfolio scope. Kalshi authorizes each
account tool call with the same user's upstream token. Opening the connector
and listing tools do not read the user's balance. A temporary provider rate
limit returns an explicit tool error and leaves the Claude connection active.

On the Windows bridge, set `KALSHI_OAUTH_TRACE=1` before launch to capture
stage names, coarse platform labels, outcomes and process-scoped correlation
IDs in `oauth-handoff.log` beside the private OAuth store. Two files rotate at
64 KiB each. The trace omits tokens, codes, raw state, cookies, URLs, accounts
and balance values. The bridge can observe token exchange and an explicit
balance tool call. Claude's connected state must be checked in Claude itself.
Remove the environment variable at the next bridge launch to turn tracing off.

## Local tests

```bash
.venv/bin/python -m pip install -r tests/requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

The unit tests use fake user tokens and no live Kalshi account. They verify
OAuth discovery, client registration, denial of unauthenticated account
requests, and routing each tool call with the current user's token.
