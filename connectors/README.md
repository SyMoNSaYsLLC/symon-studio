# Remote MCP connectors

`client.py` uses the official MCP Python SDK for Streamable HTTP sessions, initialize, paged tools/list, tools/call, session teardown, and OAuth authorization code with PKCE. Connector URLs are HTTPS endpoints without userinfo, query or fragment. Paste a server-issued bearer token if the provider uses bearer authentication. OAuth supports dynamic registration where offered. The redirect URI shown to the provider is the local Studio callback for that connector.

Discovery runs in the background so the Add connector screen can display a sign-in link. The SDK validates the returned state. The native profile uses Windows DPAPI. The Compose API uses Fernet with an independent read-only key mount. The backend encrypts tokens and registered client information in the local store. The login provider sees the browser sign-in. The Studio UI keeps tokens out of browser persistence. SDK/HTTP logging is suppressed and Uvicorn access logging is off.

Every newly discovered tool starts unchecked. Studio maps enabled tools to collision-resistant model function names and checks permission immediately before sending a call. Incoming result text/structured data goes to the model as tool output. Large results are shortened and marked.

To extend the client, keep discovery, authorization and execution in this directory. Add a new remote URL in the UI and check it against the live server. Keep protocol fixtures under tests. The [Kalshi server](../services/kalshi-mcp/README.md) runs in its own process with its own Python environment and OAuth store.
