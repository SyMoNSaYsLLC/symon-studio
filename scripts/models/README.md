# Model scripts

## Download a pinned optional profile

From the checkout, run `.\.venv\Scripts\python.exe scripts\models\download_profile.py uncensored_symon-1.0`. The helper checks existing files, downloads missing artifacts at the reviewed revision, and verifies every byte count and SHA-256 before publishing each file. A mismatch or a previous partial file stops the command for inspection. See the [profile runbook](../../docs/windows-model-profiles.md) for other aliases and the model directory override.

## Test-ModelArtifact.ps1

**Purpose:** Compare a local file with an expected SHA-256. No downloads or writes.

| Parameter | Required | Meaning |
| --- | --- | --- |
| -Path | Yes | Existing local file. Relative paths resolve against the current PowerShell directory. |
| -Sha256 | Yes | Exactly 64 hexadecimal characters from the publisher or reviewed model card. |

~~~powershell
Set-Location 'S:\SymonStudio'
& .\scripts\models\Test-ModelArtifact.ps1 -Path '.\models\symon-1.0-20b-MXFP4.gguf' -Sha256 'aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9'
~~~

Success returns a PowerShell object with File, Bytes, SHA256, and Verified. To save a receipt, pipe it to ConvertTo-Json and then Set-Content with a new file path under reports/. A missing path, directory, invalid hash or mismatch throws an error and returns no verified object.

The [model card](../../models/cards/symon-1.0-20b.md) has the distinct upstream and branded checksums. Use the [lifecycle guide](../../README.md#full-lifecycle-clone-build-convert-serve-verify) for conversion, quality, and live GPU checks.

<!-- repo-navigation -->
**Previous:** [script index](../README.md) · **Next:** [verify runtime behavior](../../tests/README.md) · [All routes](../../README.md#follow-the-project)
