$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
& (Join-Path $repo 'services\connectors\kalshi\.venv\Scripts\python.exe') -I -B (Join-Path $PSScriptRoot 'local_acceptance.py') serve
exit $LASTEXITCODE
