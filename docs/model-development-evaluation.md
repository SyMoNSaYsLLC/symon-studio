# Symon model evaluation on the Windows workstation

Studio evaluates an artifact, a runtime and a task together. The evidence below was collected on the RTX 5070 Ti (16,275 MiB as reported by its driver) on 2026-12-03. Files under `reports/` are workstation evidence and are excluded from Git.

## Release checks

| Stage | What to verify |
| --- | --- |
| Define the task | Choose the expected user-visible outcome before testing. Chat needs a correct streamed response, the coding task needs executable edge-case behavior, and image-to-image must change pixels in a known source image. |
| Identify inputs | Record the profile, publisher revision, quantization, SHA-256 of every file, runtime release, GPU, driver and context. The [profile cards](../models/cards/windows-model-profiles.md) contain the model pins. Use separate fixtures for model development and final evaluation. |
| Establish the baseline | Use one GPU workload, the same task and sampling parameters, full CUDA offload, and the existing approved model path. Capture idle, loaded, peak and released device memory. |
| Measure and compare | Separate a correct answer and its time to first visible text from raw engine throughput. Change one runtime parameter per comparison and repeat each engine test. |
| Check integration | Exercise the real browser, persisted chat, enabled MCP tools, image bytes, local listeners and shutdown. Read-only tool access depends on the operator's enablement and the connector's declaration. |
| Make a release decision | Retain regressions and failed candidates in the results. Re-run the same matrix after changing weights, adapters, runtime, driver or tool template. Return to plain `studio.py launch` and the known-good branded artifact for a rollback. |

## Application and quality checks

The native chat tests used the model profiles' 4,096-token context, one generation slot and verified CUDA buffers. A disposable Studio database kept the existing conversations and credentials out of the exercise. Headless Microsoft Edge opened the actual loopback UI. The default and Dolphin profiles streamed, saved their chat and reopened it. On Dolphin a real, enabled `get_cuda_qualification_report` call returned the recorded RTX name in the model's answer. The stock and Dolphin coders received the same three prompts with seed 42 and temperature 0.

| Model | Outcome | Measured interactive performance |
| --- | --- | --- |
| Default branded GPT-OSS 20B | Correct arithmetic, eight text chunks, 25/25 layers on CUDA | 426.1 ms to first visible chat text, 12,592 MiB peak device memory |
| Dolphin chat | Correct arithmetic, six text chunks, 33/33 layers on CUDA. The CUDA tool turn reported the RTX 5070 Ti in thirteen text chunks. | 33.9 ms to first arithmetic text, 716 ms to complete the tool turn, 6,159 MiB peak |
| Dolphin coder | Correct even-count function and empty-input unit test. It missed the empty-list bug fix. Strict code-only output passed one of three prompts. | 64.43 / 23.35 / 22.08 ms to first text, 29/29 layers, 5,876 MiB peak |
| Stock Qwen coder | All three results passed the reviewed fixtures, including the empty list and falsey last element. Two responses included Markdown fences. | 63.24 / 36.20 / 40.19 ms to first text, 29/29 layers, 5,868 MiB peak |
| SmolVLM vision | The same question asked about three different images returned the correct blue, red and green answers. Edge file upload and saved-chat reload passed. All 33 text layers and the projector ran on CUDA0. | First text in 363.7 / 105.1 / 91.0 ms respectively. Median 105.1 ms, 2,212 MiB peak |
| SDXL | 512 × 512 text-to-image, then a different valid PNG from those exact source bytes at strength 0.5. Invalid image returned HTTP 422. | 18.03 s / 6.04 s, 8,035 / 8,135 MiB peak |

The coding results cover one small function, one bug fix and one unit test. Review generated code before running a disposable fixture. Both coders keep connector tools off. The stock control performed better on these correctness checks. The Dolphin coder remains a candidate.

The local evidence directory is `reports/platform-benchmark-20261203T133019Z/`. It contains the raw GPU samples, Edge screenshots, saved chat and tool receipts, coder outputs and reviewed fixture scores, PNGs and checkpoint hashes. The owned listeners on 8091, 8093, 8765 and 8766 closed after their respective runs. The [Windows model instructions](windows-model-profiles.md) reproduce the application checks.

## Repeating the native throughput comparison

From the SYMON checkout use a normal-user PowerShell with Studio stopped. Each command writes a fresh evidence directory. Other machines can set absolute unsynced model paths from the [profile runbook](windows-model-profiles.md).

~~~powershell
Set-Location 'S:\SymonStudio'
$env:SYMON_MODEL_DIR = (Resolve-Path '.\models').Path
$env:SYMON_MODEL_FILE = (Resolve-Path '.\models\symon-1.0-20b-MXFP4.gguf').Path
$run = 'reports\throughput-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
foreach ($profile in 'symon-1.0-20b','uncensored_symon-1.0','uncensored_symon-coder-1.0','qwen2.5-coder-7b-control','symon-vision-1.0') {
    .\.venv\Scripts\python.exe -B -m tests.benchmark_profiles $profile --ubatch 128 512 --evidence "$run\$profile"
    if ($LASTEXITCODE) { throw "Benchmark failed for $profile" }
}
~~~

The runner verifies the artifact pins, selects CUDA0 explicitly, and invokes the installed `llama-bench.exe` from b12909. Each microbatch size gets a warmed 2,048-token prompt-processing test and a separate 128-token generation test. The logical batch is fixed at 2,048. Each case has three measured repetitions by default. Use `--repetitions 5` for longer comparisons. The JSON preserves per-repetition times, mean and standard deviation. Raw engine timings exclude sampling and tokenization. The vision row measures its text backbone. The three image-question turns above exercise visual encoding and answer generation together. The 200 ms VRAM samples measure the entire device. [Pinned upstream benchmark specification](https://github.com/ggml-org/llama.cpp/blob/b12909/tools/llama-bench/README.md)

### Throughput and memory on SYMON

Each value is the mean tokens per second over three timed repetitions. The complete sweep had 60 timed repetitions. Whole-device memory is the highest sample across both microbatch settings for that model. Raw measurements, sample dispersion, executable identity and per-model offload logs are in the alias-named subdirectories under `reports/platform-benchmark-20261203T133019Z/`.

| Profile | Prompt, µbatch 128 | Prompt, µbatch 512 | Decode, µbatch 128 | Decode, µbatch 512 | Peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| GPT-OSS 20B | 4,798.4 | 10,701.6 | 219.5 | 219.3 | 12,855 |
| Dolphin chat | 5,571.8 | 7,434.0 | 151.8 | 150.7 | 6,093 |
| Dolphin coder | 5,682.9 | 7,795.8 | 155.3 | 154.3 | 5,943 |
| Stock Qwen coder | 5,709.0 | 7,855.1 | 155.2 | 155.4 | 5,946 |
| SmolVLM text backbone | 14,249.9 | 37,769.9 | 752.4 | 734.5 | 1,871 |

**Native profile defaults.** The pinned server used microbatch 512 and logical batch 2,048 in this benchmark. For a 2,048-token input, prompt processing improved on all five backbones. For the default 20B it was 2.23× faster at 512 with almost identical decode throughput. The small vision backbone decoded about 2.4% faster at 128 while its prompt processing was 2.65× faster at 512. These measurements cover one GPU, two microbatch settings and single-stream inference. Actual latency also includes request handling, visual encoding when applicable, and tool round trips. The separate 131,072-token experiment measures sustained short replies and uncached 120k-token ledger retrieval on both backends. [Matched Windows and Debian results](windows-wsl-hybrid.md#sustained-131k-comparison)

The saved [CUDA qualification procedure](../services/connectors/conda/README.md) distinguishes toolkit samples, native inference and profiling permissions. On this workstation, the prior 13.0.3 qualification ran deviceQuery and vectorAdd. Its Compute Sanitizer memory check could not initialize WDDM debugging, and Nsight Compute reported a counter-permission error. Those outcomes are recorded in `reports/cuda-qualification-20261202/QUALIFICATION.md`. This benchmark uses application timings and NVIDIA device telemetry. It requires no changes to driver clocks or profiling permissions.

## Matched native and experimental WSL 2 runs

Launch one 20B backend at a time with the same branded GGUF, a 4,096-token context and one generation slot. The following benchmark reads the active Studio's health and sends requests directly to its local inference API. It leaves Studio's conversations untouched. Run the first command with native Studio active and the second only after a successful hybrid WSL launch.

~~~powershell
$env:SYMON_MODEL_DIR = (Resolve-Path '.\models').Path
$env:SYMON_MODEL_FILE = (Resolve-Path '.\models\symon-1.0-20b-MXFP4.gguf').Path
$run = 'reports\backend-pair-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
.\.venv\Scripts\python.exe -B -m tests.benchmark_backends --backend native --evidence "$run\native"
# Run separately with the experimental backend active.
.\.venv\Scripts\python.exe -B -m tests.benchmark_backends --backend wsl --evidence "$run\wsl"
~~~

The native pair is 8765/8091 and the hybrid pair is 18765/18091 (Studio/engine, all on 127.0.0.1). The hybrid supervisor also uses 18092 for its Linux proof. Both runs verify the 20B alias, file digest, 25/25 layers, CUDA buffers, context and an exact twelve-integer answer. The native check reads the loaded model path from llama.cpp. The hybrid check requires the Windows Studio's verified Linux proof for the exact ELF, mounted model path and digest.

Each receipt includes the exact prompt and settings, an unmeasured warmup, three timed answers, token usage, available engine timings, first-visible-text times, and raw 200 ms GPU samples. End-to-end throughput includes all completion tokens, including model reasoning before visible text. Sampling and measuring the two backends sequentially avoids competing for VRAM.

| Backend | Correct answers | Median first visible text | Median completion tokens/s, end to end | Median engine decode tokens/s | Peak device MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Windows b12909, branded 20B | 3/3 | 637.31 ms | 182.48 | 202.07 | 12,628 |
| WSL 2, first-party Linux ELF | 3/3 | 691.41 ms | 169.39 | 188.34 | 12,483 |

On SYMON the native receipt and GPU CSV are in `reports/wsl-host-preflight-20261203T134209Z/native-comparison/`. After enabling Virtual Machine Platform and a normal restart, the Linux engine ran in Debian 13.5 Trixie on the same RTX. The Linux run measured 124.63 ms median to first streamed token. A second native run measured first streamed token including reasoning (94.17 ms median), first visible text (630.56 ms), decode (203.61 tokens/s) and end-to-end (184.87 tokens/s). Its raw receipt is in `reports/hybrid-host-20261203T134238Z/matched-ttft/`. The native session was stopped before the next GPU backend was started. To exercise the experimental Studio UI paths after an approved WSL setup, `python -m tests.live_model_profiles --backend wsl --expect symon-1.0-20b --evidence reports/hybrid-chat.json` and `python -m tests.live_vision --backend wsl --evidence reports/hybrid-vision.json` target only hybrid Studio. These UI checks create test conversations in the active Studio data store.

### Edge UI checks in a private hybrid session

The optional UI test uses the same Windows Playwright and installed Microsoft Edge as the [browser test guide](../tests/README.md). It verifies that port 18765 represents the prepared session, independently authenticates the active Linux engine and checks the private session database when reopening each chat. Disable connector tools in the disposable session for these model-only checks.

~~~powershell
# Use the absolute private run directory printed by the hybrid launcher for each profile.
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install playwright==1.65.3
$run20b = Join-Path $env:LOCALAPPDATA 'SymonStudio\hybrid-runs\trial-20b'
$runVision = Join-Path $env:LOCALAPPDATA 'SymonStudio\hybrid-runs\trial-vision'
# Run against the corresponding active session, one profile at a time.
& $py -B -m tests.live_hybrid_browser --run-dir $run20b --distro SymonDebianLab --expect symon-1.0-20b --evidence reports\hybrid-edge-20b.json
& $py -B -m tests.live_hybrid_browser --run-dir $runVision --distro SymonDebianLab --expect symon-vision-1.0 --evidence reports\hybrid-edge-vision.json
~~~

For 20B this requires the correct arithmetic answer, multiple streamed text deltas, and the same rendered answer after reload. For vision it uploads three PNGs through the actual file input. Each uses the same filename and question, with blue, red or green pixels as the only change. Each answer must match its image and survive reload. Receipts contain file hashes, expected answers, text-chunk counts and pass flags. The PNG fixtures are temporary.

### Independent LAN reachability check

On the Studio host, confirm the serving mode is ready on its loopback ports and inspect the process-owned listeners. From a **different machine on the same LAN**, substitute the Windows host's LAN address into the commands below while the selected mode is running. Use the ports for that mode. Every TCP probe should return `False`. Record the date, mode, port and boolean result. The check can be repeated from a second IPv6-capable machine if the host has a LAN IPv6 address.

~~~powershell
# Run on the independent LAN machine.
$studioHost = '<Windows host LAN address>'
$modePorts = 18765,18091,18092 # or 8765,8091 for native
foreach ($port in $modePorts) {
    [pscustomobject]@{Port=$port; Reachable=(Test-NetConnection -ComputerName $studioHost -Port $port -InformationLevel Quiet)}
}
~~~

On SYMON the three hybrid ports responded on loopback and refused or timed out on the Ethernet addresses. The Debian guest also timed out on all three using its separately routed WSL network. A probe from another physical LAN computer remains unverified.
