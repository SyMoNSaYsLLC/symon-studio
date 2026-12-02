# Symon Studio scripts

Run project-owned helpers from the Git root. A fresh checkout contains these scripts. For machine-local diagnostics, use the [tools manual](../tools/README.md). Windows service launchers belong under [deploy](../deploy/README.md).

| Task | Entry point | Result |
| --- | --- | --- |
| Verify an artifact | [Test-ModelArtifact.ps1](models/Test-ModelArtifact.ps1) | File path, byte count, SHA-256 and Verified=True, or a terminating error |
| Set up, build, and serve | [Root lifecycle guide](../README.md) | Local Windows Studio or a separately qualified engine |
| Convert and quantize a candidate | [Model onboarding](../models/cards/MODEL-ONBOARDING.md) | Pinned inputs, test artifacts and a promotion decision |

## Verify a model artifact

**Prerequisites:** PowerShell 5.1 or 7, a readable file, and the expected hash from the publisher or a [reviewed model card](../models/cards/symon-1.0-20b.md). No GPU, network, or credentials are needed.

~~~powershell
Set-Location 'S:\SymonStudio'
& .\scripts\models\Test-ModelArtifact.ps1 -Path '.\models\symon-1.0-20b-MXFP4.gguf' -Sha256 'aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9'
~~~

The script reads the full file, so an 11+ GiB model takes time. Verified=True means the bytes match, not that the model loads or uses CUDA. If the hashes differ, stop and compare the file variant and revision. Do not change the checksum to make the check pass. See the [parameter and output reference](models/README.md).

## Add a script

Put reusable project tasks here by function. Put host launchers under deploy and experiments with their qualification evidence. Document the required versions, working directory, exact command, inputs, outputs, exit behavior, side effects and one likely failure. Test a success and a failure before making the script part of the normal workflow.

<!-- repo-navigation -->
**Previous:** [project map](../README.md#project-map) · **Next:** [use workstation diagnostics if needed](../tools/README.md) · [All routes](../README.md#follow-the-project)
