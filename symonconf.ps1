$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    Write-Error 'Set up the Studio Python environment before running symonconf.'
    exit 1
}
& $python -I -B (Join-Path $PSScriptRoot 'services\connectors\workspace\symonconf.py') @args
exit $LASTEXITCODE
