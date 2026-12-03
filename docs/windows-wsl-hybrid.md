# Windows Studio with Debian WSL2 inference

The Windows-native UI runs at [127.0.0.1:8765](http://127.0.0.1:8765/). The hybrid UI runs at [127.0.0.1:18765](http://127.0.0.1:18765/). In hybrid mode Windows hosts the web app, chat database, MCP client and credentials. The first-party Linux CUDA engine listens on guest loopback port 18091 and publishes signed runtime evidence on 18092. Use one inference engine at a time on SYMON’s RTX 5070 Ti.

## Prepare an existing checkout

The PowerShell commands in this guide start at the checkout root. On SYMON that directory is S:\SymonStudio. On another machine substitute your checkout directory and the actual model directory. Install the Windows Python 3.14 environment using the root README. The hybrid supervisor uses the Debian system Python.

~~~powershell
Set-Location 'S:\SymonStudio'
$root = (Get-Item -LiteralPath '.').FullName
$py = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$env:SYMON_MODEL_DIR = (Resolve-Path '.\models').Path
$env:SYMON_MODEL_FILE = (Resolve-Path (Join-Path $env:SYMON_MODEL_DIR 'symon-1.0-20b-MXFP4.gguf')).Path
$pin = 'aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9'
if ((Get-FileHash -LiteralPath $env:SYMON_MODEL_FILE -Algorithm SHA256).Hash -ne $pin) { throw 'Branded GGUF hash mismatch.' }
~~~

The operator supplies the existing branded GGUF. Each Linux launch verifies it again along with the ELF, shared libraries and any selected projector or adapter. Keep profile-specific model files at their paths relative to the model directory. [Model pins](../models/cards/windows-model-profiles.md)

## Native Windows launch and fallback

Run one of these in an ordinary PowerShell after setting the paths above. Stop the foreground launcher with Ctrl+C. It closes its UI and model listener. The plain launch has a 4,096-token context. The explicit high-memory command selects 131,072 tokens and requires a supported 20B profile.

~~~powershell
& $py -B studio.py launch
# For the high-context run, after stopping the preceding launcher
& $py -B studio.py launch --context 131072
~~~

In another PowerShell, use `nvidia-smi -l 1` to watch idle, load, generation and release. Optional display switching has its own Windows controller and recovery command. On SYMON, a verified one-time handoff transferred the existing AMD-only 1920 × 1080 at 75 Hz session to the tracked guard. Repeating `studio.py server-display` preserved the layout and original dual-monitor recovery snapshot. The Windows display guard runs in the signed-in user session. [Windows display switch](../runtime/README.md#standalone-windows-display-switch)

## Prepare a new Debian guest once

SYMON already has a registered Debian 13.5 Trixie WSL2 instance, **SymonDebianLab**, with its own ext4.vhdx under S:\SymonStudioWSL\SymonDebianLab. It uses the existing Windows NVIDIA driver. The physical dual-boot Debian installation is separate. For an existing instance, inspect its registry name and BasePath and skip installation.

~~~powershell
wsl.exe --status
wsl.exe --list --verbose
Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction SilentlyContinue | Get-ItemProperty | Select-Object DistributionName,BasePath
~~~

A host with Virtual Machine Platform disabled requires an approved Administrator PowerShell step. On SYMON, DISM returned 3010 and the feature became enabled after the operator saved work and restarted normally. [Microsoft’s feature instructions](https://learn.microsoft.com/en-us/windows/wsl/install-manual#step-3---enable-virtual-machine-feature)

~~~powershell
dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
~~~

For a **fresh** guest and an unused destination only, run this from normal Windows PowerShell. Ubuntu packages are not added to Debian’s apt sources. The setup script extracts two individually checked NVIDIA runtime packages into the user’s private engine directory. [Pinned release and user libraries](../scripts/hybrid/README.md) · [NVIDIA CUDA on WSL](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

~~~powershell
$distro = 'SymonDebianLab'
$destination = 'S:\SymonStudioWSL\SymonDebianLab'
$registered = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction SilentlyContinue | Get-ItemProperty | Select-Object -ExpandProperty DistributionName)
if ($registered -contains $distro -or (Test-Path -LiteralPath $destination)) { throw 'Existing distro or destination. Inspect the installed instance.' }
$parent = Split-Path -Parent $destination
New-Item -ItemType Directory -Force -Path $parent | Out-Null
wsl.exe --install Debian --name $distro --location $destination --version 2 --no-launch
if ($LASTEXITCODE) { throw 'Debian installation failed.' }
wsl.exe -d $distro -u root --exec /usr/sbin/useradd --create-home --shell /bin/bash symonlab
if ($LASTEXITCODE) { throw 'Inspect the Debian user setup.' }
wsl.exe --manage $distro --set-default-user symonlab
if ($LASTEXITCODE) { throw 'Cannot set the distro user.' }
wsl.exe -d $distro -u root --exec apt-get update
if ($LASTEXITCODE) { throw 'Debian package index update failed.' }
wsl.exe -d $distro -u root --exec apt-get install -y --no-install-recommends python3 curl ca-certificates libgomp1 libstdc++6 libssl3t64
if ($LASTEXITCODE) { throw 'Guest dependency setup failed.' }
$linuxRoot = (wsl.exe -d $distro -u symonlab --exec wslpath -a -u $root).Trim()
wsl.exe -d $distro -u symonlab --exec /usr/lib/wsl/lib/nvidia-smi
if ($LASTEXITCODE) { throw 'The Linux GPU interface is unavailable.' }
wsl.exe -d $distro -u symonlab --cd $linuxRoot --exec sh scripts/hybrid/prepare-engine.sh /home/symonlab/.local/share/SymonStudio/engine-619b918f
if ($LASTEXITCODE) { throw 'Pinned engine setup failed.' }
~~~

SYMON’s Debian guest has KDE Plasma 6.3.6, Kate 25.04.3 and Konsole 25.04.2. Kate registered on a private D-Bus in an offscreen test, WSLg’s display socket was present, and the package transaction added zero running services and zero listening TCP endpoints. An interactive full Plasma desktop was outside this test. KDE packages are optional for inference.

## Launch the hybrid session

**PowerShell A** owns the Linux engine. Run the checkout setup block at the top first. For the high-memory 20B profile, this requests 131,072 tokens, one slot, a logical batch of 2,048 and the commissioned microbatch of 1,024. The engine verifies the effective context and slot count from its own API, reads both batch sizes from the real startup log, and checks that KV banks are on CUDA0 before signing readiness. The Windows attacher independently checks the selected WSL2 distro and process identity.

~~~powershell
$distro = 'SymonDebianLab'
$alias = 'symon-1.0-20b'
$run = Join-Path "$env:LOCALAPPDATA\SymonStudio\hybrid-runs" ([guid]::NewGuid().ToString('N'))
& $py -B -m runtime.hybrid_studio prepare --profile $alias --context 131072 --ubatch 1024 --run-dir $run
if ($LASTEXITCODE) { throw 'Hybrid session preparation failed.' }
$linuxRoot = (wsl.exe -d $distro -u symonlab --exec wslpath -a -u $root).Trim()
$linuxModels = (wsl.exe -d $distro -u symonlab --exec wslpath -a -u $env:SYMON_MODEL_DIR).Trim()
$descriptor = (wsl.exe -d $distro -u symonlab --exec wslpath -a -u (Join-Path $run 'session.json')).Trim()
if ($LASTEXITCODE -or !$linuxRoot -or !$linuxModels -or !$descriptor) { throw 'Check the guest mount paths.' }
Write-Host "In PowerShell B at the checkout root, run this after Linux reports Ready:"
Write-Host ".\.venv\Scripts\python.exe -B -m runtime.hybrid_studio attach --distro $distro --run-dir ""$run"""
wsl.exe -d $distro -u symonlab --cd $linuxRoot --exec python3 -B -m runtime.hybrid_engine --session-file $descriptor --engine-dir /home/symonlab/.local/share/SymonStudio/engine-619b918f --models $linuxModels
~~~

**PowerShell B** owns the Windows UI. Open it at the same checkout root and execute the attach command printed by A, including the generated absolute run directory. Open [hybrid Studio](http://127.0.0.1:18765/) in Windows Edge once the UI reports ready. The session keeps its SQLite database and private descriptor under the user’s LocalAppData. Only share the run directory name with the local test commands. Keep the descriptor out of evidence bundles. The Linux startup evidence is saved under the Debian user’s home at .local/state/SymonStudio/hybrid/RUN_ID/engine.cuda.log.

To stop this **interactive** session, press Ctrl+C in B, then Ctrl+C in A. Verify release before starting another GPU workload:

~~~powershell
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object LocalPort -in 18765,18091,18092 | Select-Object LocalAddress,LocalPort,OwningProcess
nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv
~~~

The listener query should return no rows. To roll back, run the native launch command. This procedure creates no Windows service. The real tests ran in a signed-in user session. Persistence through sign-out, Windows startup or reboot requires separate qualification.

**Other profiles and capacities.** Remove both tuning arguments from the prepare command for the standard 4,096-token 20B, the 4,096-token vision profile, or either 512-token LoRA lab profile. Use a fresh session per load. The allowed 20B contexts are 4,096, 32,768, 65,536, 98,304, 114,688, 122,880 and 131,072. Tuned microbatches are 128, 256, 512, 1,024 and 2,048. Both fields are fixed for the life of the session. A legitimate long context consumes real KV memory even at idle. Use model accuracy, measured decode speed, whole-board VRAM and temperature to decide which settings suit a workload.

## Repeat the checks

Use a third Windows PowerShell at the checkout root with the same model environment variables. Set the active run path to the printed directory from A. Each acceptance command needs a fresh output path.

~~~powershell
$py = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$r = 'reports\hybrid-review-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory $r -ErrorAction Stop | Out-Null
# Use the actual absolute path printed by A
$run = Read-Host 'Absolute hybrid run directory'
& $py -B -m tests.live_model_profiles --backend wsl --expect symon-1.0-20b --evidence "$r\studio-chat.json"
$edgeDeps = Join-Path (Get-Location).Path 'envs\hybrid-edge'
if (!(Test-Path (Join-Path $edgeDeps 'playwright'))) {
    & $py -B -m pip install --only-binary=:all: --target $edgeDeps playwright==1.65.3 greenlet==3.5.6
    if ($LASTEXITCODE) { throw 'Edge test dependency did not install.' }
}
$env:PYTHONPATH = $edgeDeps
& $py -B -m tests.live_hybrid_browser --run-dir $run --distro SymonDebianLab --expect symon-1.0-20b --visible --evidence "$r\edge-chat.json"
~~~

The 4,096-token comparison uses `-m tests.benchmark_backends --backend wsl --evidence "$r\short"`. For the explicitly tuned 131,072-token profile, run the Edge retrieval, direct engine retrieval and heat tests **one at a time**. Run the browser test before enabling a connector. Edge sends the entire 394,159-byte ledger through the composer, checks the exact checkpoint across streamed chunks and reopens the full prompt and answer. Its receipt includes the byte count and SHA-256. The Studio prompt limit on this profile is 524,288 UTF-8 bytes. Its 131,072-token context also includes the model's chat template, history and output. The direct test independently measures the ledger with the engine's tokenizer. For the Windows comparison, start the native 131,072-token launcher, use a fresh evidence directory, and repeat the direct retrieval, short benchmark and both thermal commands with `--backend native`.

~~~powershell
& $py -B -m tests.live_hybrid_browser --run-dir $run --distro SymonDebianLab --expect symon-1.0-20b --long-context --evidence "$r\edge-long.json"
if ($LASTEXITCODE) { throw 'Long-context Edge acceptance failed.' }
& $py -B -m tests.long_context_retrieval --backend wsl --evidence "$r\long-retrieval"
if ($LASTEXITCODE) { throw 'Long-context retrieval failed. Inspect its receipt.' }
& $py -B -m tests.benchmark_backends --backend wsl --context 131072 --evidence "$r\short-131k"
if ($LASTEXITCODE) { throw 'The matched short request failed.' }
& $py -B -m tests.thermal_benchmark --backend wsl --context 131072 --workload decode --seconds 900 --evidence "$r\thermal-decode"
if ($LASTEXITCODE) { throw 'The sustained generation test failed.' }
& $py -B -m tests.thermal_benchmark --backend wsl --context 131072 --workload prefill --seconds 180 --evidence "$r\thermal-prefill"
~~~

The decode workload repeats the short generation case for at least 15 minutes. The separate three-minute prefill workload reprocesses the approximately 120k-token ledger with its prompt cache disabled and checks the returned marker on every request. Each timed run finishes its last request. Compare runs with matching context, batch and microbatch from both real startup logs. Windows uses the pinned binary's batch defaults.

For **vision**, choose symon-vision-1.0 during preparation and omit context and microbatch overrides. Run `tests.live_vision --backend wsl --evidence "$r\vision.json"` and repeat the browser test with the new run directory and `--expect symon-vision-1.0`. Edge uploads three images under the same filename, asks the same question, and reopens each saved conversation.

For **LoRA**, create three sequential low-context sessions with the aliases symon-qwen-lab, symon-lora-lab and symon-lora-lab after a full stop and fresh launch. Run `& $py -B -m scripts.training.eval_api --port 18091 --alias symon-qwen-lab` for the base. Use symon-lora-lab for the other two. The evaluator reads the same fixed held-out routing fixture and three general-instruction controls. These sessions reuse the pinned adapter and base.

## Acceptance on SYMON

The post-restart guest identified the RTX via the Windows driver 621.47 under Linux kernel 6.18.58.1-microsoft-standard-WSL2, Python 3.13.5 and glibc 2.41. A CUDA driver kernel returned all 256 expected results. The first-party engine matched SHA-256 619b918f3f0ac3629c1270320460893627fb8c78d0d4cb22f08e827380d0f35a. Both engines used the same verified branded GGUF. A 4,096-token comparison used the same prompt, deterministic settings, one slot, one warmup and three measured correct requests per backend.

| 4,096-token case | Native Windows | Debian WSL2 |
| --- | ---: | ---: |
| Full CUDA layer offload | 25/25 | 25/25 |
| Median first streamed token | 94.17 ms | 124.63 ms |
| Median first visible answer text | 630.56 ms | 691.41 ms |
| Median engine decode | 203.61 tokens/s | 188.34 tokens/s |
| Median end-to-end completion | 184.87 tokens/s | 169.39 tokens/s |
| Sampled peak device memory during measured requests | 12,628 MiB | 12,483 MiB |

The Debian-backed Studio streamed a correct Edge chat answer and reopened the saved conversation. The model completed a source-file read through Windows Studio’s enabled MCP tool. The Debian vision profile ran 33/33 text layers and its projector on CUDA0, answered blue, red and green correctly through actual Edge file uploads, and reloaded all three saved turns. Sign-in for a private cloud connector belongs to the Studio session. A signed-in Drive or GitHub read requires its own credential and acceptance check.

At 131,072 tokens and microbatch 512, both native and Debian used 3,072 MiB plus 18 MiB of CUDA KV memory. Each engine recovered the exact marker from 120,054 uncached prompt tokens. In the separate Debian Edge test, Studio streamed the marker in nine text chunks and reopened the complete 394,159-byte prompt and answer from the saved session. The native training evaluation scored 0/6 base and 5/6 adapted, with five held-out matches after a fresh PEFT reload. Three separate Debian GGUF engine sessions using the same held-out routing fixture also scored 0/6 base, 5/6 with the adapter and 5/6 after a fresh adapter load. The three unrelated instruction controls scored 1/3, 0/3 and 0/3 respectively. The adapter improves this routing task and regresses on those controls. [Model development evaluation](model-development-evaluation.md) · [Separate vLLM lab](vllm-lab.md)

**Local network scope.** Windows listed the hybrid UI, engine and proof sockets on 127.0.0.1 only. All three answered local controls and rejected connections to SYMON’s physical Ethernet addresses from Windows. Debian’s separate virtual network namespace also timed out connecting to the Windows Ethernet address on all three ports. An independent physical LAN observer was unavailable. To complete that check, while the UI is healthy, run the following from a separate LAN computer using SYMON’s actual LAN address. Each probe should return False.

~~~powershell
$studioLan = Read-Host 'LAN address of SYMON'
18765,18091,18092 | ForEach-Object { [pscustomobject]@{Port=$_; Reachable=(Test-NetConnection $studioLan -Port $_ -InformationLevel Quiet)} }
~~~

On SYMON, receipts are under reports/wsl-live-20261203-postboot. Each real profile load has its own readiness, raw engine CUDA log and shutdown evidence when stopped. The acceptance directories include Edge, transcript reload, validated GPU and network receipts. These operator-local evidence files and model weights are excluded from Git.

### Sustained 131k comparison

On December 3, 2026, Windows build `b12909-04586184c` and Debian engine `symoneural-llm-619b918f` ran one at a time on the same RTX 5070 Ti. Both used the pinned branded 20B GGUF, 25/25 GPU layers, a 131,072-token slot, logical batch 2,048 and microbatch 512. Each workload used identical request settings on both backends. The HTTP client ran on Windows.

| Measured result | Native Windows | Debian WSL2 |
| --- | ---: | ---: |
| Correct short replies / measured time | 1,110 / 900.3 s | 1,044 / 900.5 s |
| Median short-reply decode | 199.93 tokens/s | 188.28 tokens/s |
| Median time to first streamed token / first visible answer | 99 / 639 ms | 109 / 683 ms |
| Short-reply peak board memory / GPU temperature | 15,512 MiB / 69.4 °C | 15,438 MiB / 68.4 °C |
| Exact ledger retrievals / measured time | 7 / 189.6 s | 6 / 202.2 s |
| Median ledger prompt processing | 4,568.81 tokens/s | 3,671.08 tokens/s |
| Median time to first visible ledger answer | 27.00 s | 33.61 s |
| Ledger peak board memory / GPU temperature | 15,471 MiB / 80.5 °C | 15,409 MiB / 77.6 °C |

Every ledger request evaluated 120,054 uncached prompt tokens and returned the exact middle-record marker. Each timed interval included its final complete request. Board memory includes other GPU clients. Neither backend reported a hardware or software thermal slowdown in the one-second telemetry samples. The four local receipt directories are `thermal-native-131k`, `thermal-debian-131k`, `thermal-native-prefill` and `thermal-debian-prefill`.

### Debian microbatch selection

With the desktop on Radeon, the 20B ran each microbatch on the RTX at the same 131,072-token context. Every retrieval verified the middle record in 120,054 uncached input tokens. All model layers and both KV banks stayed on CUDA. Board-memory readings include other GPU clients.

| Microbatch | Correct long requests | Median prompt tokens/s | Median decode with long prompt, tokens/s | Peak board memory | WDDM shared memory during retrieval |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | 6/6 | 3,671.08 | 104.21 | 15,409 MiB | 260–262 MiB |
| 1,024 | 6/6 | 3,682.47 | 103.70 | 15,650 MiB | 400–402 MiB |
| 2,048 | 5/5 | 3,188.43 | 85.33 | 15,733 MiB | 803–804 MiB |

The fresh 1,024-microbatch session completed 1,045 correct short replies in 900.1 seconds. Median engine decode was 188.50 tokens/s and the 95th-percentile time to first visible text was 700 ms. At 512 the comparable results were 188.28 tokens/s and 701 ms. At 2,048, long prompt processing fell to 3,188.43 tokens/s.

At 1,024, sustained short generation peaked at 68.6 °C. The long retrievals averaged 97.7% GPU utilization and 280 W, reached 100% utilization and 77.9 °C, and drove the two reported GPU fans to 2,224 and 2,221 RPM. The GPU reported its software power cap in 174 of 200 long-workload samples, with zero sampled thermal slowdowns.

**The commissioned Debian setting is 1,024.** Before the second sustained run, we set tolerances of 2% for median generation and prefill throughput and 5% for 95th-percentile first-visible latency, with all replies correct and zero hardware or software thermal slowdown samples. The larger setting was preferred when it passed every check. The selection applies to this model and this machine with one active user. The ordinary native Windows profile retains its default settings.

After a fresh launch at that setting, installed Microsoft Edge sent the 394,159-byte ledger through Windows Studio. The answer arrived in nine text chunks and reloaded with the full prompt. A second chat answered the arithmetic control in eight chunks and reloaded. The model then called the enabled local source reader and streamed the correct runtime identifier in 21 chunks. The temporary tool grant was cleared afterward.
