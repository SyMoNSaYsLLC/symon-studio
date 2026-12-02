[CmdletBinding()]
param(
    [string]$VisualStudio = 'C:\Program Files\Microsoft Visual Studio\18\Community',
    [string]$CudaRoot,
    [string]$MsvcRoot,
    [ValidateRange(1, 12)][int]$Jobs = 6
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$source = Join-Path $root 'src\image-runtime\stable-diffusion.cpp'
$build = Join-Path $root 'build\image-runtime-cuda'
if (!$CudaRoot) { $CudaRoot = Join-Path $root 'envs\cuda-13.5\Library' }
$CudaRoot = (Resolve-Path -LiteralPath $CudaRoot).Path
$vcvars = Join-Path $VisualStudio 'VC\Auxiliary\Build\vcvars64.bat'
$ninja = Join-Path $VisualStudio 'Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja\ninja.exe'
$nvcc = Join-Path $CudaRoot 'bin\nvcc.exe'
$pin = 'f93d45bb33bccf15ccfd8df63202b63431c7dc83'
foreach ($required in @($vcvars, $ninja, $nvcc, "$source\CMakeLists.txt", "$source\ggml\CMakeLists.txt")) {
    if (!(Test-Path -LiteralPath $required -PathType Leaf)) { throw "Missing required input $required" }
}

$vars = if ($MsvcRoot) { 'call "' + $vcvars + '" >nul && set' }
        else { 'call "' + $vcvars + '" -vcvars_ver=14.44 >nul && set' }
$configured = & "$env:SystemRoot\System32\cmd.exe" /d /c $vars
if ($LASTEXITCODE -ne 0) { throw 'MSVC 14.44 x64 environment setup failed.' }
foreach ($line in $configured) {
    $pair = $line -split '=', 2
    if ($pair.Count -eq 2 -and $pair[0] -match '^(PATH|INCLUDE|LIB|LIBPATH|VCINSTALLDIR|VCTOOLSINSTALLDIR|VCTOOLSVERSION|VSCMD_[A-Za-z0-9_]+|WINDOWSSDKDIR|WINDOWSSDKVERSION|UCRTVERSION|UNIVERSALCRTSDKDIR)$') {
        [Environment]::SetEnvironmentVariable($pair[0], $pair[1], 'Process')
    }
}
if ($MsvcRoot) {
    $MsvcRoot = (Resolve-Path -LiteralPath $MsvcRoot).Path
    $stock = $env:VCToolsInstallDir.TrimEnd('\')
    foreach ($key in @('PATH', 'INCLUDE', 'LIB', 'LIBPATH', 'VCToolsInstallDir')) {
        $value = [Environment]::GetEnvironmentVariable($key, 'Process')
        if ($value) {
            [Environment]::SetEnvironmentVariable($key, $value.Replace($stock, $MsvcRoot, [StringComparison]::OrdinalIgnoreCase), 'Process')
        }
    }
    $env:VCToolsVersion = Split-Path -Leaf $MsvcRoot
}
$msvcBin = Join-Path $env:VCToolsInstallDir 'bin\Hostx64\x64'
$compiler = Join-Path $msvcBin 'cl.exe'
if ($env:VCToolsVersion -notlike '14.44.*' -or !(Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw 'The qualified MSVC 14.44 x64 toolset is required.'
}
$env:CUDA_PATH = $CudaRoot
$env:Path = "$msvcBin;$CudaRoot\bin;$env:Path"
$env:INCLUDE = "$CudaRoot\include;$env:INCLUDE"
$env:LIB = "$CudaRoot\lib;$env:LIB"

$argsForCMake = @(
    '-S', $source, '-B', $build, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release',
    "-DCMAKE_MAKE_PROGRAM=$ninja", "-DCUDAToolkit_ROOT=$CudaRoot", "-DCMAKE_CUDA_COMPILER=$nvcc",
    "-DCMAKE_C_COMPILER=$compiler", "-DCMAKE_CXX_COMPILER=$compiler", "-DCMAKE_CUDA_HOST_COMPILER=$compiler",
    '-DCMAKE_CUDA_FLAGS=--use-local-env', '-DCMAKE_CUDA_ARCHITECTURES=120a-real', '-DSD_CUDA=ON',
    '-DGGML_NATIVE=OFF', '-DGGML_BACKEND_DL=OFF', '-DGGML_CUDA_NCCL=OFF', '-DSD_BUILD_EXAMPLES=ON',
    '-DSD_SERVER_BUILD_FRONTEND=OFF', '-DSD_WEBP=OFF', '-DSD_WEBM=OFF', '-DSD_CUDA_CUTLASS_PATH:PATH=',
    '-DGIT_EXE:FILEPATH=', '-DCMAKE_DISABLE_FIND_PACKAGE_Git=TRUE', '-DSDCPP_BUILD_VERSION=master-1171-f93d45b',
    "-DSDCPP_BUILD_COMMIT=$pin"
)
& cmake.exe @argsForCMake
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& cmake.exe --build $build --target sd-cli --parallel $Jobs
exit $LASTEXITCODE
