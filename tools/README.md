# Symon Studio tools

This is the workstation tools manual. Git carries this index, not vendor binaries, installers, caches, or generated reports. A fresh checkout will not contain the workstation copies below. Recreate tools from their documented upstream revisions and locks. Reusable project scripts are indexed in [scripts/](../scripts/README.md).

## Quick task reference

| Task | Use | Result |
| --- | --- | --- |
| Confirm GPU, driver, or memory | NVIDIA driver utility, nvidia-smi | GPU identity and device-wide telemetry |
| Confirm compiler and installed packages | Miniforge, the CUDA prefix, and nvcc | Exact package set and compiler version |
| Confirm a CUDA program sees the GPU | deviceQuery | Device name, compute capability and Result = PASS |
| Measure transfers or inspect a CUDA trace | nvbandwidth or Nsight | Transfer results or trace, not an inference benchmark |
| Confirm MCP tools are visible | Pinned MCP Inspector CLI | Catalog from the local connector |
| Verify a model file already on disk | [Model hash script](../scripts/models/README.md) | Trusted checksum match without rewriting weights |

## CUDA and host inspection

**Prerequisites:** Windows, the installed NVIDIA driver, and the local CUDA 13.5 prefix for developer tools. CUPTI and NVML probes also use Studio's root Python environment.

~~~powershell
Set-Location 'S:\SymonStudio'
$tool = '.\tools\cuda-devtools\Invoke-CudaTool.ps1'
& $tool nvidia-smi '--query-gpu=name,memory.used,utilization.gpu' --format=csv
& $tool nsys
& $tool ncu
& $tool compute-sanitizer
& $tool cupti
& $tool nvml
~~~

No-argument Nsight and Sanitizer calls report versions, not successful profiling or debugging. CUPTI and NVML check their APIs without changing system settings. For actual profiler commands and platform support, see the workstation CUDA tool notes (workstation-only: `cuda-devtools/README.md`; not included in a clone) and qualification report (workstation-only: `../reports/cuda-qualification-20261202/QUALIFICATION.md`; not included in a clone), both local to SYMON. Hardware-counter access and WDDM memcheck had separate failures; a successful version probe doesn't clear either one. Nsight Visual Studio Edition is unverified. CUDA-GDB is a separate Linux/QNX tool, not a Windows command.

## Conda and CUDA samples

~~~powershell
Set-Location 'S:\SymonStudio'
& .\tools\miniforge\Scripts\conda.exe --version
& .\tools\miniforge\Scripts\conda.exe list --prefix 'S:\SymonStudio\envs\cuda-13.5'
& .\envs\cuda-13.5\Library\bin\nvcc.exe --version
& .\tools\devicequery-13.5-ninja\deviceQuery.exe
~~~

A valid deviceQuery reports the RTX 5070 Ti and Result = PASS. If deviceQuery is missing or differs from the receipt, rebuild from the matching samples revision in a fresh build directory. See the local toolkit recipes and receipts (workstation-only: `../reports/cuda-qualification-20261202/toolkit/README.md`; not included in a clone). For nvbandwidth, review the exact recorded arguments before running a new measurement:

~~~powershell
$receipt = Get-Content .\reports\cuda-qualification-20261202\toolkit\nvbandwidth-copies.json -Raw | ConvertFrom-Json
$receipt.argv
~~~

Record buffer size, test count, direction, driver, and target GPU alongside results. Do not compare bandwidth results taken under different settings as if they were identical tests.

## Inspect a local MCP endpoint

Start the CUDA MCP in one terminal using the [Windows launcher](../deploy/windows/cuda/start-local.ps1). Do not start another instance if the port is already in use. In a second terminal, with Node installed and the pinned Inspector 2.17.0 package present:

~~~powershell
Set-Location 'S:\SymonStudio'
& .\tools\mcp-inspector-local\node_modules\.bin\mcp-inspector.cmd --cli --transport http --server-url http://127.0.0.1:8766/mcp --method tools/list --format json --quiet
~~~

Expected: the tool list includes get_cuda_qualification_report. Connection refused means the service is not listening at that URL. A listed tool is not proof that calling it succeeds. Use the local acceptance walkthrough (workstation-only: `../reports/cuda-qualification-20261202/acceptance/LOCAL-ACCEPTANCE.md`; not included in a clone) for the recorded call and evidence; do not copy credentials into logs.

## What each other item is for

| Local item | Use or maintenance |
| --- | --- |
| conda-pkgs/ | Separate tool-side package cache; use Conda, not individual extracted files. The qualified prefixes' recorded caches are documented in envs (workstation-only: `../envs/README.md`; not included in a clone). |
| cuda-samples-v13.0/, cuda-samples-v13.5/ | Reference source for the matching sample versions. The receipts above identify the exact revisions and build commands. |
| devicequery-13.5-build/, devicequery-13.5-ninja/ | Generated sample builds. Use the qualified Ninja binary shown above for the known check. |
| msvc-14.44-qualification/ | Staged v143 compiler for the matched Windows builds, not a global compiler install. See the local build recipe (workstation-only: `../build/README.md`; not included in a clone). |
| nvbandwidth-v0.11.0/, nvbandwidth-v0.11.0-build/ | Reference source and compiled transfer test; use the recorded arguments above. |
| mcp-inspector-local/ | Separate Node install. Its package-lock.json pins the package tree; in that folder npm ci recreates node_modules. This is not part of Studio's launch. |
| symon-conda-mcp/ | Legacy local copy retained for existing registrations. Make future changes in the [canonical service](../services/connectors/conda/README.md), not both places. |
| brand-symon-gguf.py | One-off metadata rewrite for the pinned upstream 20B GGUF, not a general quantizer. Uses fixed paths and refuses to replace the existing branded output. See [model records](../models/cards/symon-1.0-20b.md). Leave the current file in place. |
| Miniforge installer and cuda-13.5-setup.log | Historical setup inputs and logs. Do not run the installer when only checking the existing environment. |

## Update a tool without changing the baseline

Record the publisher, immutable revision or checksum, host prerequisites, and exact commands. Stage updates separately; run the version probe and a representative workload, and save results under reports/. Retain the last qualified version until the replacement passes. See the [project engineering standard](../docs/engineering-standard.md).

<!-- repo-navigation -->
**Previous:** [script index](../scripts/README.md) · **Next:** [interpret the acceptance checks](../tests/README.md) · [All routes](../README.md#follow-the-project)
