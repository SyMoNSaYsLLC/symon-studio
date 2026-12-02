$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($env:RAVENCALC_API_KEY)) {
    throw 'Set RAVENCALC_API_KEY in this process to match the local RavenCalc app before starting.'
}
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
& (Join-Path $repo '.venv\Scripts\python.exe') -B (Join-Path $repo 'services\connectors\ravencalc\server.py') --transport http
exit $LASTEXITCODE
