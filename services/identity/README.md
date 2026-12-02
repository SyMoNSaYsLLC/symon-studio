# Sign in with Symon

This Windows pilot is an OpenID Connect issuer for apps that want to sign in
Symon users. Pocket ID handles passkeys, client registration, consent and token
issuance. The launcher runs the issuer and a separate Caddy process on loopback.

## Run locally

Use Windows x64 and Studio's existing Python 3.14 venv with `pywin32` from the
root requirements. The launcher verifies the staged, official Caddy 2.11.9
Windows x64 executable at `C:\ProgramData\KalshiBridge\bin\caddy.exe`. Use
`--caddy` with an absolute path if that exact binary is stored elsewhere.

```powershell
Set-Location 'S:\SymonStudio'
.\.venv\Scripts\python.exe -I -B .\services\identity\run.py download
.\.venv\Scripts\python.exe -I -B .\services\identity\run.py serve
```

Open [http://localhost:8792/setup](http://localhost:8792/setup) on SYMON for
the first administrator enrollment and passkey. Use `localhost` as written.
The browser associates the passkey with the issuer's host. To test with a
disposable account and clients, use `serve --ephemeral` instead. Ctrl+C stops
both owned processes. Windows job supervision also closes their listeners if
the launcher exits unexpectedly.

| Boundary | Address |
| --- | --- |
| Browser/RP issuer through the separate Caddy process | `http://localhost:8792` |
| Private Pocket ID HTTP listener | `127.0.0.1:8791` |
| Private Pocket ID task coordination | `127.0.0.1:8793/UDP` |
| Health through Caddy | `GET /healthz` returns 204 |
| Discovery | `/.well-known/openid-configuration` |
| Authorization | `/authorize` |
| Token exchange | `/api/oidc/token` |
| Public signing keys | `/.well-known/jwks.json` |

`http://localhost` is for this on-machine pilot. For any other machine an OIDC
issuer needs its own reviewed HTTPS hostname, origin and client callback
configuration. The checked-in [Caddyfile](../../deploy/windows/identity/Caddyfile)
binds only loopback and has no admin listener. It rejects other HTTP hostnames.
State lives in `%LOCALAPPDATA%\SymonStudio\identity`, with a locally generated
encryption key and SQLite. Keep the key and database together when backing up.
User signups are disabled. Version checks, analytics and external icon lookup
are disabled. Ctrl+C also removes the state directory of a disposable run.

## Connect an app

In the admin UI, add one **OIDC Client** for the app. Register its exact callback
URL and choose the users or groups allowed to sign in. Start with `openid` and
request profile or email only if the app uses it. For a public client require
S256 PKCE. A server-side confidential client keeps its own secret on its server.
The app verifies the issuer, audience, expiration, signature and nonce of the
ID token and correlates the returned state. Use issuer and subject together as
the account identifier. [Pocket ID client setup](https://pocket-id.org/docs/setup/connect-an-app)

Google's sign-in is the model for an ID token issued to a named app. GitHub's
human OAuth flow uses an access token and an authenticated user lookup. GitHub's
remote MCP uses delegated GitHub access. An app that signs a user in with Symon
still needs a separate Kalshi grant to read that user's portfolio. The identity
server does not store Kalshi, Google or GitHub user credentials. [Google OIDC](https://developers.google.com/identity/openid-connect/openid-connect) · [GitHub OAuth](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps) · [GitHub MCP](https://github.com/github/github-mcp-server)

## Provenance and rollback

- Pocket ID 2.19.3, source commit `c0abd9322d0a67e200434baacc662e9c7cde1389`.
  The Windows x64 binary is 81,219,584 bytes and is verified on download and
  launch against SHA-256 `714e2d66cd483b2c643784b3a3c2dfee2d26bfdb8fd8bbc75b1d61d4e29a43e1`.
  It resides under ignored `build\symon-identity`. [Official release](https://github.com/pocket-id/pocket-id/releases/tag/v2.19.3) · [BSD-2-Clause license](https://github.com/pocket-id/pocket-id/blob/v2.19.3/LICENSE)
- Caddy 2.11.9 Windows x64 is verified against SHA-256
  `2622e239c79df700b0eb92cbd950d1edee365e155a7859f358f0e55f002df591`.
  Only the separate identity Caddy process reads this component's config.
- To roll back the pilot, stop the identity launcher. Archive the identity data
  and key together if the pilot has users. Remove the identity component by
  reverting its local task commit. A public route and an issuer migration are
  outside this pilot.
