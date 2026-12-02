#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Path,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$Sha256
)
$ErrorActionPreference = 'Stop'
$item = Get-Item -LiteralPath $Path
if ($item -isnot [IO.FileInfo]) { throw 'Path must name a file.' }
$actual = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash
if ($actual -ine $Sha256) { throw "SHA-256 mismatch. Expected $Sha256; got $actual." }
[pscustomobject]@{ File = $item.FullName; Bytes = $item.Length; SHA256 = $actual; Verified = $true }
