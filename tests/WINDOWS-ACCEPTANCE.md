# Windows acceptance · 1 December 2026

**Release status: partial.** The Windows-native comparison passed the clean-checkout web, GPU and live MCP tests. The physical displays switched and restored twice. The WSL 2 Compose stack and the complete container-backed Server → Gaming → Server cycle are unverified.

## Checkout and runtime

A fresh clone from private GitHub main, under the current user's local app-data directory, was fast-forwarded to implementation commit `12435f5c9c206ef70b5c4cedc6b7c590c039ebe0`. The tracked checkout was clean. CPython 3.14.7 x64 created a new venv. The README's pip install and `pip check` passed. The clean-clone download was interrupted during a Windows session event. Rerunning `studio.py download-model` downloaded all 12,109,566,624 bytes to the default path and verified the pinned SHA-256. Both native CUDA archive digests passed verification.

The configured alias was `symon-1.0-20b`, context 4,096, driver 621.47, RTX 5070 Ti, 16,303 MiB reported VRAM. The native comparison reported **25/25 GPU layers** and positive CUDA model, KV and compute buffers. The model buffer was 10,949.38 MiB. Windows showed separate 127.0.0.1 listeners on 8091 and 8765.

## Model → API → browser → MCP

| Check | Observed result |
| --- | --- |
| Visible Edge UI, native comparison | The first answer arrived in 43 text deltas. Reload and reopen restored the saved turn. |
| Kalshi | Submitting `https://symoneural.com/mcp/kalshi` timed out during real MCP discovery. No successful Kalshi connection, sign-in or call. |
| Independent live tool | Microsoft Learn connected through the Add connector form. The test enabled `microsoft_docs_search`. The local model selected it, Studio showed Completed, and supplied the result to the model. The final response arrived in 29 text deltas and identified the object returned by PowerShell Get-Location. |
| Offline tests | 10 passed. Includes an in-process OAuth/PKCE exchange and authenticated MCP call using synthetic data, encrypted credential persistence, permission revocation, streaming function fragments, startup rollback logic and rejection of foreign Compose containers. No production identity-provider sign-in was exercised. |
| Source assets | Both logo files, both artwork files and `symoneural.css` matched the supplied website backup byte-for-byte. |

## Physical monitors and resource readings

The dedicated physical-display test used the same clean checkout and a separately verified, byte-identical model copy in the native comparison runtime. Windows validated the full layout and the AMD-only target. Twice it made the BenQ GL2480 (AMD DP, 1920×1080 at 75 Hz) the sole active primary monitor. The RTX returned a real completion on both occasions. Twice the controller restored the Dell AW2721D on NVIDIA as primary at (0,0), 2560×1440 at **239.970 Hz**, and the BenQ to (2560,183) at 75 Hz. Both outputs' rotation and scaling matched. The switch required neither an adapter disable nor a reboot.

| Native comparison sample | GPU memory used, MiB | Host RAM used, MiB |
| --- | ---: | ---: |
| AMD-only cycle 1, model loaded | 12,316 | 27,349 |
| AMD-only cycle 2, model loaded | 12,481 | 27,701 |
| Immediately after stopping that native runtime | 871 | 20,155 |
| After final browser test and native shutdown | 1,200 | 16,435 |

These are whole-machine samples. Container RAM and GPU release under WSL remain unmeasured. At the end both original monitor paths were active, the recovery snapshot was cleared and neither Studio port had a listener.

## Compose and service continuity

Pinned Compose v5.8.1 validated the configuration including the ingress profile. All four Linux amd64 base-image digests were resolved against the registry. The first-party runtime tarball and ELF server hashes matched the Server repository's custody manifest. The Linux Python dependency pins resolved.

Docker Desktop/CLI was absent. Windows reported WSL 2 virtualization unavailable, Virtual Machine Platform disabled, and no installed WSL distribution. The controller was invoked in the order `server`, `gaming`, `server`. Both server attempts exited during preflight. Gaming reported no recorded running stack. No Compose image was built or started here. Container-based inference, route ordering, GPU release and repeated full mode transitions are outstanding. No public route was configured, so there is no separately authorized external Studio endpoint to probe.

The existing public website timed out before and after testing. Across the final native browser test, all 26 unrelated local listener bindings retained their original PIDs. Across the longer build window, 22 of the first 34 retained their PIDs. The earlier Cloudflared readiness probe returned HTTP 200 with one ready connection. Its process and readiness listener were absent at the later check. Windows logged a Start-menu restart request at 18:23 Eastern, before the physical tests at 18:30. The host retained its earlier boot time. The cause of the missing listeners was not established. No Studio operation targeted the website, Cloudflared, other services or WSL distributions.
