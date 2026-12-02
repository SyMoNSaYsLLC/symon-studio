# RavenCalc reference connector

Studio's connector client (services/connectors/client.py) discovers and calls a real tool hosted
by this MCP server. RavenCalc itself stays in its
[existing repository](https://github.com/SyMoNSaYsLLC/symoneural-ravencalc).
The adapter calls its authenticated POST /api/compute route for a first
derivative only. It does not reimplement the parser or math engine.

1. Run the current RavenCalc app in standalone mode on 127.0.0.1:8000, using
   its existing Windows instructions and a non-placeholder RAVENCALC_API_KEY.
2. Open a separate PowerShell in the Studio checkout. Set RAVENCALC_API_KEY in
   that shell to the same key securely, without putting it in shell history,
   Studio's bearer-token field, or Git. Then run:

   ~~~powershell
   & .\deploy\windows\ravencalc\start-local.ps1
   ~~~

3. In Studio, select Add connector > Symon RavenCalc (or enter
   http://127.0.0.1:8767/mcp). Leave the bearer token blank, discover tools and
   enable ravencalc_differentiate. In a new chat ask: "Use RavenCalc to
   differentiate x^3 with respect to x and show the steps." Expect 3*x**2;
   check the tool status to distinguish a tool call from a model-only answer.
4. Ctrl+C stops the adapter without stopping RavenCalc or Studio.

For local MCP clients that can launch a subprocess, run server.py without
arguments for stdio. No listener is opened in that mode. For Studio's browser
workflow, the Studio backend uses the fixed loopback MCP URL. Neither path
uses IIS, Caddy, a tunnel, or a public binding. No remote deployment is provided.
