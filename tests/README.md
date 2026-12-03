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

Add isolated regressions to `test_studio.py`. Keep tests requiring a GPU, remote services, or browser interaction explicit and separate from test discovery.

## Windows model profile acceptance

Use the [profile runbook](../docs/windows-model-profiles.md) to reproduce standalone coding comparisons, streamed Studio replies, a model-selected read-only tool call, the chained SDXL render and the return to 20B. Live receipts are written under the ignored reports directory.

For a running private hybrid 20B session, add `--layout` to `python -m tests.live_hybrid_browser` with the session's `--run-dir`, `--distro`, `--expect symon-1.0-20b`, and a new `--evidence reports/<run>/receipt.json` path. Edge streams a real answer, reopens the saved chat, and checks sidebar navigation and composer visibility at desktop and phone widths. Screenshots are saved beside the receipt.

## 20B long-context retrieval

Start the native launcher with `studio.py launch --context 131072` to reserve the branded 20B model's full training context. Set the same `SYMON_MODEL_DIR` and `SYMON_MODEL_FILE` in the test shell. The ordinary launcher uses 4,096 tokens. Run one backend at a time.

~~~powershell
$out = 'reports\retrieval-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
.\.venv\Scripts\python.exe -B -m tests.long_context_retrieval --backend native --evidence $out
~~~

With a qualified 131,072-token hybrid session active, repeat with `--backend wsl` and a fresh evidence directory. The test submits the same 7,381-row synthetic ledger through the Studio-owned engine's loopback API. It requires the exact middle record, about 120,000 actual input tokens, full GPU layer offload and zero cached input tokens. The receipt includes first streamed token, first visible text, engine timings and sampled GPU telemetry. The same ledger fits the Studio chat composer when the 131,072-token 20B profile is active.

For a sustained comparison, run the following workloads in order on the loaded server. Repeat on the other backend with a fresh output directory. Use `nvidia-smi -l 1` in a separate Windows terminal to watch the device during loading, inference and shutdown.

~~~powershell
$backend = 'native' # or 'wsl' for the isolated Debian engine
$out = 'reports\thermal-' + $backend + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
.\.venv\Scripts\python.exe -B -m tests.thermal_benchmark --backend $backend --context 131072 --seconds 900 --evidence "$out\decode"
if ($LASTEXITCODE) { throw 'Inspect the decode run before continuing.' }
.\.venv\Scripts\python.exe -B -m tests.thermal_benchmark --backend $backend --context 131072 --workload prefill --seconds 180 --evidence "$out\prefill"
~~~

The first workload generates and checks twelve multiples of seven in every streamed reply. The second repeatedly retrieves the required middle record from the uncached ledger and checks each reply. Each run includes 30 seconds of loaded idle, a warmup, the timed requests and 60 seconds of loaded cooldown. The JSONL contains per-request latency, token counts and engine timings. The CSV records one-second Windows driver samples, including die temperature, device memory, board power, both GPU fan tachometers when available, clocks and throttle reasons. Unsupported sensors appear as N/A.

## Windows image acceptance

After starting `studio.py launch-images`, run `tests/live_images.py --evidence .\reports\images-acceptance` with Studio's Python. The test generates one PNG per mode, rejects an invalid source and records sampled RTX memory. Use a new evidence directory for each run. [Image setup, exact commands and rollback](../docs/windows-images.md)


## Physical display check

With the explicit native comparison running, `python -m tests.live_display` exercises AMD-only and exact original topology twice on the actual outputs, including a real GPU completion with the NVIDIA monitor off. It restores the initial layout before returning. This is a separate display check. Full Compose acceptance still requires `server`, `gaming`, `server`, real inference, GPU-release verification, and the browser flow against that stack.

<!-- repo-navigation -->
**Previous:** [project map](../README.md#project-map) · **Next:** [check the finish line](../README.md#finish-line) · [All routes](../README.md#follow-the-project)
