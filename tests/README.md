# Verification

From the checkout, run the offline regression checks with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

These check GPU evidence parsing, URL validation, DPAPI encryption, an in-process MCP OAuth authorization-code exchange including PKCE and authenticated discovery/call, callback state, enablement, revocation and fragmented model tool calls with an in-process fixture. They do not connect to Kalshi or generate a GPU reply.

## Clean Windows acceptance

Follow the root README in a fresh Git clone, including both downloads and launch. Open Studio, send a prompt, reload the saved conversation, add the Kalshi URL, and use one explicitly enabled read-only tool. Record the connector URL, actual discovery outcome, tool name and final streamed reply. If Kalshi is unavailable, use the separately named Microsoft Learn check in the root README.

For a repeatable Edge UI check with a running Studio, use a second shell in the checkout:

```powershell
.\.venv\Scripts\python.exe -m pip install playwright==1.65.3
.\.venv\Scripts\python.exe tests\live_browser.py --visible --kalshi-tool search_markets --prompt "Use search_markets to find one market about inflation."
```

This creates real saved conversations, checks the actual page response for multiple model deltas, reloads history, adds the selected server through the form, enables a tool, and checks for a completed call plus the final answer. The Kalshi check fails if Kalshi is unavailable. Use `--microsoft-learn` by itself for a separately requested Microsoft Learn check. Run against a fresh local Studio data store for a first-run proof. The launcher and server stay on loopback.

For the integrated Kalshi bridge and Caddy, use the [Windows loopback verification](../deploy/windows/kalshi/README.md). This exercises the real processes without signing in to a Kalshi account.

With a local 20B Studio session running and all connector tools disabled, the layout check saves one real chat, reopens its streamed answer, and exercises sidebar search, navigation, keyboard focus, and composer visibility at 1280×820, 390×844, and 320×568. After installing Playwright as above, run the following in the checkout. The default Studio port is 8765. Supply `--port` for a different loopback session. The optional evidence directory must be new.

```powershell
.\.venv\Scripts\python.exe tests\live_browser.py --layout --layout-evidence ("reports\layout-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
```

Add isolated regressions to `test_studio.py`. Keep tests requiring a GPU, remote services, or browser interaction explicit and separate from test discovery.

## Windows image acceptance

After starting `studio.py launch-images`, run `tests/live_images.py --evidence .\reports\images-acceptance` with Studio's Python. The test generates one PNG per mode, rejects an invalid source and records sampled RTX memory. Use a new evidence directory for each run. [Image setup, exact commands and rollback](../docs/windows-images.md)


## Physical display check

With the explicit native comparison running, `python -m tests.live_display` exercises AMD-only and exact original topology twice on the actual outputs, including a real GPU completion with the NVIDIA monitor off. It restores the initial layout before returning. This is a separate display check. Full Compose acceptance still requires `server`, `gaming`, `server`, real inference, GPU-release verification, and the browser flow against that stack.

<!-- repo-navigation -->
**Previous:** [project map](../README.md#project-map) · **Next:** [check the finish line](../README.md#finish-line) · [All routes](../README.md#follow-the-project)
