# Windows Studio with a WSL2 CUDA engine on SYMON

**The working native UI is at [127.0.0.1:8765](http://127.0.0.1:8765/).** On December 3, 2026, the WSL2 test stopped at the Windows feature check. A fresh distribution, Linux CUDA execution, hybrid Edge chat, hybrid vision and hybrid adapter reload all await a working guest. Keep using the native UI while the feature decision is pending.

## Machine and measurements

| Check | Observed on SYMON |
| --- | --- |
| Host | Windows 11 Pro 26H2, build 26300.9974. WSL 3.0.5.0, kernel 6.18.58.1-1, default version 2, zero distributions. The WSL feature is enabled and VirtualMachinePlatform is disabled. |
| Capacity before launch | RTX 5070 Ti, driver 621.47, 1,151 / 16,303 MiB in use. 77.4 GiB available of 95.8 GiB RAM. S: had 194.1 GiB free on NTFS. |
| Native 20B | b12909-04586184c, branded SHA-256 `aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9`, 4,096 context, one slot, CUDA 25/25. GPU buffers in MiB were model 10,949.38, KV 18.00, compute 94.77. Edge displayed the active model and GPU. |
| Native direct comparison | One warmup and three correct streamed arithmetic sequences. Median first **visible** text 637.31 ms, median engine decode 202.07 tokens/s, end-to-end 182.48 completion tokens/s including reasoning. Loaded 12,524 MiB, peak 12,628 MiB. On a second matched run with first-token instrumentation, median first token was 94.17 ms, first visible text 630.56 ms, decode 203.61 tokens/s and end-to-end 184.87 tokens/s. The native session is still loaded, so its post-shutdown reading is pending. |
| Native 20B load and release in a separate, completed session | 1,116 MiB before launch, 12,481 MiB after load, 12,592 MiB sampled peak, 1,108 MiB after shutdown. The two owned listeners closed. See reports/platform-benchmark-20261203T133019Z/rollback-run.json. |
| Native vision | Blue, red and green classified correctly with the same prompt. 33/33 layers and the projector on CUDA. Edge uploaded a blue PNG and reopened the saved answer. Whole-device VRAM 1,100 MiB before, 2,212 peak, 1,108 after. |
| Native LoRA lab | Six held-out prompts. Base 0/6, adapter 5/6, fresh PEFT reload 5/6. Native CUDA GGUF serving separately confirmed 0/6 and 5/6 with 25/25 layers. Three unrelated controls regressed from 1/3 to 0/3. Keep this adapter experimental. |
| Reachability | Native Studio and llama-server listened on 127.0.0.1 only. Connecting to either port on SYMON's own Ethernet address failed. Independent LAN testing and all three hybrid listeners remain untested. |
| Runtime identity | The Linux ELF and its release library hashes were checked on Windows. The engine executable SHA-256 is 619b918f3f0ac3629c1270320460893627fb8c78d0d4cb22f08e827380d0f35a. vLLM is a separate experimental backend with no Linux GPU result here. |

## Native launch and stop

These are interactive Windows PowerShell commands for this workstation. Open a separate PowerShell and run **nvidia-smi -l 1** to watch the whole GPU before launch, after load, during a reply and after shutdown. Stop that monitor with Ctrl+C.

~~~powershell
Set-Location 'S:\SymonStudio'
$env:SYMON_MODEL_DIR = 'S:\SymonStudio\models'
$env:SYMON_MODEL_FILE = 'S:\SymonStudio\models\symon-1.0-20b-MXFP4.gguf'
.\.venv\Scripts\python.exe -B studio.py launch
~~~

Open http://127.0.0.1:8765/. Ctrl+C in that foreground launcher's terminal stops its Studio and inference processes together. Verify release with Get-NetTCPConnection and record a GPU sample after shutdown. These are user-session launches. Unattended startup and persistence across sign-out or reboot have not been verified.

## Unblock WSL2

The current non-administrator shell cannot enable the missing feature. The scoped proposal, requiring approval and an elevated Windows PowerShell, is:

~~~powershell
dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
~~~

Inspect DISM's result. If Windows requires a restart, schedule it with the operator's separate approval. Recheck wsl.exe --status and the feature state before proceeding. No other Windows feature change was identified. Keep the existing Linux partitions offline throughout. [Microsoft's Virtual Machine Platform instructions](https://learn.microsoft.com/en-us/windows/wsl/install-manual#step-3---enable-virtual-machine-feature)

## Prepare the Linux engine after WSL2 works

Use **Ubuntu 24.04 LTS x86-64**. Studio's pinned CUDA container stage uses the same Ubuntu baseline, the runtime uses glibc symbols through 2.38 and the pinned CUDA userspace packages target Ubuntu 24.04. The guest uses the Windows NVIDIA driver's WSL interface. This experiment uses standard WSL localhost forwarding with identifiable loopback listeners. If the host networking mode cannot provide those listeners, stop at the failed check. [NVIDIA's WSL driver guidance](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

Create a *new* distro on S:. Check that both its name and destination are free. Start its first interactive session to complete the Ubuntu user setup.

~~~powershell
$registered = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction SilentlyContinue | Get-ItemProperty | Select-Object -ExpandProperty DistributionName -ErrorAction Stop)
if ($registered -contains 'SymonStudioLab') { throw 'The distro name is already registered. Inspect before continuing.' }
if (Test-Path 'S:\SymonStudioWSL\SymonStudioLab') { throw 'Destination already exists. Inspect before continuing.' }
wsl.exe --install Ubuntu-24.04 --name SymonStudioLab --location S:\SymonStudioWSL\SymonStudioLab --version 2 --no-launch
if ($LASTEXITCODE) { throw 'Installation did not complete. Inspect the result before starting a distribution.' }
wsl.exe --list --verbose
wsl.exe --distribution SymonStudioLab
~~~

In Ubuntu, use the normal distro user. If one of the listed OS packages is absent, install only the missing userspace dependency in the new distro before staging the engine. Relevant userspace dependencies include python3, curl, ca-certificates, tar, coreutils, dpkg, libc-bin, libgcc-s1, libstdc++6, libgomp1 and libssl3t64. Fresh Ubuntu WSL images may need the guest's libgomp1 package for OpenMP. [Ubuntu 24.04.5 WSL package manifest](https://releases.ubuntu.com/noble/ubuntu-24.04.5-wsl-amd64.manifest) The Linux supervisor uses Python 3.11+ and its standard library. Start from a fresh engine destination. The script downloads the pinned first-party release and two NVIDIA runtime packages into that distro, verifies checksums, extracts locally and checks dynamic library resolution. Existing model files remain in place on S:.

~~~bash
set -e
cd /mnt/s/SymonStudio
test -c /dev/dxg
/usr/lib/wsl/lib/nvidia-smi
python3 --version
if ! dpkg-query -W -f='${Status}' libgomp1 2>/dev/null | grep -qx 'install ok installed'; then
    sudo apt-get update
    sudo apt-get install --no-install-recommends libgomp1
fi
sh scripts/hybrid/prepare-engine.sh "$HOME/.local/share/SymonStudio/engine-619b918f"
sha256sum models/symon-1.0-20b-MXFP4.gguf
~~~

Compare the digest against `aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9`. The first real CUDA workload below is a completion by the hash-verified ELF. Seeing the GPU in nvidia-smi is a detection check. Preparing the engine can coexist with native Studio. Stop the owned native engine **before starting Linux inference** to free the RTX for a fair comparison.

## Start one isolated hybrid session

Use **two Windows PowerShell windows**. Use the same run name in both. Each new load needs a fresh name. The tested Windows Studio uses the existing Python 3.14 environment, the same UI and Windows MCP client, and a disposable SQLite store next to a private session descriptor under the current user's LocalAppData. The descriptor contains a session secret. Keep it out of source control and evidence bundles.

In window A, set the profile and new run name, prepare the descriptor and start the Linux supervisor in the foreground:

~~~powershell
Set-Location 'S:\SymonStudio'
$distro = 'SymonStudioLab'
$profile = 'symon-1.0-20b'
$runName = 'hybrid-20b-01'
$run = Join-Path "$env:LOCALAPPDATA\SymonStudio\hybrid-runs" $runName
.\.venv\Scripts\python.exe -B -m runtime.hybrid_studio prepare --profile $profile --run-dir $run
if ($LASTEXITCODE) { throw 'Hybrid preparation failed.' }
$descriptor = (wsl.exe -d $distro --exec wslpath -a -u (Join-Path $run 'session.json')).Trim()
if ($LASTEXITCODE -or !$descriptor) { throw 'Cannot locate the session descriptor in this distro.' }
$guestHome = (wsl.exe -d $distro --exec printenv HOME).Trim()
if ($LASTEXITCODE -or !$guestHome) { throw 'Cannot determine the Linux user home.' }
wsl.exe -d $distro --cd /mnt/s/SymonStudio --exec python3 -B -m runtime.hybrid_engine --session-file $descriptor --engine-dir "$guestHome/.local/share/SymonStudio/engine-619b918f" --models /mnt/s/SymonStudio/models
~~~

Wait for Linux readiness. In window B, attach Windows Studio. The controller checks the selected distro, owning processes, signed readiness, full layer offload, CUDA buffers, a successful completion and the advertised alias. Linux saves the raw, matched device, layer, buffer and optional projector or adapter lines under ~/.local/state/SymonStudio/hybrid/<run_id>/engine.cuda.log with owner-only access. A failed check leaves this mode unavailable.

~~~powershell
Set-Location 'S:\SymonStudio'
$runName = 'hybrid-20b-01'
$run = Join-Path "$env:LOCALAPPDATA\SymonStudio\hybrid-runs" $runName
.\.venv\Scripts\python.exe -B -m runtime.hybrid_studio attach --run-dir $run --distro SymonStudioLab
~~~

In Edge on **this Windows host**, open http://127.0.0.1:18765/ after attachment succeeds. Linux owns inference on 18091 and the proof listener on 18092. No Claude client or extra connector authorization is needed for chat, vision or the adapter test.

## Exercise the hybrid round trip

Use a third Windows PowerShell. Set the paths once. Use a new receipt directory for each comparison.

~~~powershell
Set-Location 'S:\SymonStudio'
$env:SYMON_MODEL_DIR = 'S:\SymonStudio\models'
$env:SYMON_MODEL_FILE = 'S:\SymonStudio\models\symon-1.0-20b-MXFP4.gguf'
$py = '.\.venv\Scripts\python.exe'
$r = 'reports\hybrid-pair-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory $r -ErrorAction Stop | Out-Null
~~~

1. With **native only** running, run the first command below before switching. With **hybrid 20B only** running, run the second and third. Both benchmark runs check the same branded hash and 4,096 context, send the identical prompt and settings, use one warmup and three timed requests, and save raw GPU samples. Engine decode and first visible output are separate timings.

~~~powershell
& $py -B -m tests.benchmark_backends --backend native --evidence "$r\native"
# Switch backend, then:
& $py -B -m tests.benchmark_backends --backend wsl --evidence "$r\linux"
& $py -B -m tests.live_model_profiles --backend wsl --expect symon-1.0-20b --evidence "$r\linux-studio-chat.json"
~~~

2. Drive installed Microsoft Edge through the real Windows UI. The browser test verifies a streamed correct answer, reloads the saved chat and checks its ID belongs to the isolated database. An ordinary Edge tab also opens the same UI. SYMON has Playwright 1.65.3 and greenlet 3.5.6 under the ignored envs directory. In a fresh checkout install the browser-test dependencies in the indicated separate directory once. Run the following in acceptance window C.

~~~powershell
$edgeDeps = 'S:\SymonStudio\envs\hybrid-edge'
if (!(Test-Path (Join-Path $edgeDeps 'playwright'))) {
    & $py -m pip install --only-binary=:all: --target $edgeDeps playwright==1.65.3 greenlet==3.5.6
    if ($LASTEXITCODE) { throw 'Edge test dependencies did not install.' }
}
$env:PYTHONPATH = $edgeDeps
$run20b = Join-Path "$env:LOCALAPPDATA\SymonStudio\hybrid-runs" 'hybrid-20b-01'
& $py -B -m tests.live_hybrid_browser --run-dir $run20b --distro SymonStudioLab --expect symon-1.0-20b --visible --evidence "$r\linux-edge-chat.json"
~~~

3. Stop each hybrid session with **Ctrl+C in window B, then Ctrl+C in window A**. Verify the three listeners close and record whole-device memory. Reuse the same RTX sequentially. Reload with profile **symon-vision-1.0**, fresh run name **hybrid-vision-01** in both windows. From window C run:

~~~powershell
& $py -B -m tests.live_vision --backend wsl --evidence "$r\linux-vision.json"
$runVision = Join-Path "$env:LOCALAPPDATA\SymonStudio\hybrid-runs" 'hybrid-vision-01'
& $py -B -m tests.live_hybrid_browser --run-dir $runVision --distro SymonStudioLab --expect symon-vision-1.0 --visible --evidence "$r\linux-edge-vision.json"
~~~

   The Edge check uploads three identically sized solid blue, red and green PNGs under the same filename. It asks “What is the main color of this image? Answer with the color name.” in a fresh conversation for each image and reopens each saved answer. Saved conversations preserve the attachment marker and answer.

4. Use fresh sessions in this exact order. Keep window C open, use the same held-out fixture and score each session while its correct alias is loaded. The adapter stays immutable.

| Run name | Profile | Command in window C |
| --- | --- | --- |
| hybrid-base-01 | symon-qwen-lab | `& $py -B -m scripts.training.eval_api --port 18091 --alias symon-qwen-lab > "$r\base.json"` |
| hybrid-adapter-01 | symon-lora-lab | `& $py -B -m scripts.training.eval_api --port 18091 --alias symon-lora-lab > "$r\adapter.json"` |
| hybrid-reload-01 | symon-lora-lab, after full shutdown and relaunch | `& $py -B -m scripts.training.eval_api --port 18091 --alias symon-lora-lab > "$r\reload.json"` |

   Check the fixture hash, six routing results, three unrelated controls and the independent fresh-load score in each output. Baseline reference is 0/6 → 5/6 → 5/6. Record whatever Linux actually returns.

5. For the final usable session, reselect **symon-1.0-20b** with a fresh run name and start windows A and B again. Leave that session open only after its checks pass. On SYMON inspect listener addresses and the distro's TCP endpoints. From **another machine on the same LAN**, test each port at SYMON's LAN IP. Record both the successful local check and the three refused or timed-out connections. A local Ethernet-address probe alone cannot establish reachability from another device.

~~~powershell
Get-NetTCPConnection -State Listen | Where-Object LocalPort -in 18765,18091,18092 | Select-Object LocalAddress,LocalPort,OwningProcess
wsl.exe -d SymonStudioLab --exec ss -lnt
# On a second LAN machine, substitute SYMON's actual LAN IP.
$studioLan = '<SYMON LAN IP>'
18765,18091,18092 | ForEach-Object { [pscustomobject]@{Port=$_; Reachable=(Test-NetConnection $studioLan -Port $_ -InformationLevel Quiet)} }
~~~

To return to native at any stage, stop both owned hybrid terminals, check those three listeners have closed, then use the native launch command. This preserves other WSL workloads, remote-access services, existing chat data and the original model files.

## Evidence retained on SYMON

All paths below are under S:\SymonStudio. Machine receipts are ignored by Git.

| Evidence | Relative path |
| --- | --- |
| Windows build, features, hardware, access snapshot | reports/wsl-host-preflight-20261203T134209Z/preflight.json |
| First-token timing, repeated matched requests and raw GPU samples | reports/hybrid-host-20261203T134238Z/matched-ttft/receipt.json and gpu.csv |
| Earlier matched requests and GPU samples | reports/wsl-host-preflight-20261203T134209Z/native-comparison/receipt.json and gpu.csv |
| Process-owned native listeners, host Ethernet probes, real Edge page | reports/hybrid-host-20261203T134238Z/native-ready.json, edge-ready.json and native-edge-playwright.json |
| Native blue/red/green and saved Edge conversation | reports/vision-qualification-20261203T133242Z/vision1-controls.json and vision1-browser.json |
| Native held-out/reload and CUDA serving | models/adapters/lora/symon-routing-20261203/qualification.json and gguf/serving-cuda.json |
| Model-to-MCP source read | reports/studio-source-chat-20261203T133644Z/source-chat.json |
| Model profiles, coders, images and GPU benchmark | reports/platform-benchmark-20261203T133019Z/ |
