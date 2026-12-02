$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
& (Join-Path $repo '.venv\Scripts\python.exe') -B (Join-Path $repo 'services\connectors\conda\local_http.py')
exit $LASTEXITCODE
