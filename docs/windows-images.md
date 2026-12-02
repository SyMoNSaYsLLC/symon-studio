# Images on Windows

Studio's opt-in image mode opens the usual browser app on `127.0.0.1:8765`. It reserves the GPU for one image at a time. Saved chats and connector settings are still available. Stop this mode and restart Studio in chat mode to send messages.

## Source and model

| Component | Pin and evidence |
| --- | --- |
| Historical Windows generator | `symoneural-image-generator_20251226-2249`, archived as `FIXED_20251227-1156`. The worker used a single job and `StableDiffusion3Pipeline` with SD3.5 Large as its default. The worker consumes only a prompt. The archive's MIT notice is incomplete. Studio reuses the workflow without copying that app, its account system, or its billing. |
| Historical image-to-image | Symon MoE `orchestration/image_pipeline.py`, SHA-256 `3f6ccc3196ec88a307e22bd161047cf29992d9c1ec727831d0de498358f059da` across two recovered copies. Its dedicated CLI accepts an input image and denoising strength for `stable-diffusion.cpp`. The old runtime revision and successful render were not stated in the recovered code. |
| Studio runtime | `stable-diffusion.cpp` release `master-1171-f93d45b`, commit `f93d45bb33bccf15ccfd8df63202b63431c7dc83`. Its GGML gitlink is `a30080c041b263044264b4dac3d043b3cdf6653b`. Both are MIT. The recovered runtime tree omitted the original executable and a verifiable revision. [Release](https://github.com/leejet/stable-diffusion.cpp/releases/tag/master-1171-f93d45b) |
| Studio checkpoint | Stability AI SDXL Base 1.0 at revision `462165984030d82259a11f4367a4eed129e94a7b`, `sd_xl_base_1.0.safetensors`, 6,938,078,334 bytes, SHA-256 `31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b`. CreativeML Open RAIL++-M. This exact SDXL file is in the earlier `SyMoNeuRaL_MOE_2.0/models/sd` project. Its metadata and bytes matched the same checkpoint restored for Studio. [Model file and license](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/tree/462165984030d82259a11f4367a4eed129e94a7b) |

The historical AUTOMATIC1111 helper checks whether PyTorch can see CUDA. It does not run an image request. The archived December discussion identifies SD3.5 Large as the earlier Windows baseline. The older MOE 2.0 project includes PNG outputs and a pinned SDXL checkpoint. Its PNGs omit the provenance needed to tie each output to a checkpoint and GPU. The tests below record new evidence for each mode.

## Install and build

Start from the [root README setup](../README.md#set-up-a-fresh-checkout) through the Python install. Images use Windows x64, CPython 3.14, CMake 4.4.4, Ninja 1.13.2, MSVC 14.44 and CUDA 13.5.37 for the RTX 5070 Ti. The qualified CUDA environment on SYMON is `envs/cuda-13.5`. Install the C++ x64/x86 toolset and Windows SDK through Visual Studio if absent. See the [local CUDA tools](../tools/README.md) for the existing environment and compiler layout.

If the CUDA environment is missing, use Conda 26.9.4 with the exact package and SHA-256 list exported from the qualified prefix. Run this from the root of Studio with your existing Conda executable:

```powershell
conda create --yes --prefix (Join-Path $PWD 'envs\cuda-13.5') --file .\scripts\images\cuda-13.5-win-64.explicit.txt
& .\envs\cuda-13.5\Library\bin\nvcc.exe --version
```

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install --require-hashes --only-binary=:all: --no-deps -r requirements-images-windows.txt

$sd = 'f93d45bb33bccf15ccfd8df63202b63431c7dc83'
$ggml = 'a30080c041b263044264b4dac3d043b3cdf6653b'
$archiveDir = Join-Path $PWD 'src\image-runtime\archives'
$source = Join-Path $PWD 'src\image-runtime\stable-diffusion.cpp'
New-Item -ItemType Directory -Path $archiveDir -Force | Out-Null
if (Test-Path -LiteralPath $source) { throw 'Reuse the existing verified source or move it aside first.' }
$fetches = @(
  @{Repo='stable-diffusion.cpp'; Ref=$sd; Sha='99152826a1d553d311abcbe422c3e9e7a8c5466177e0e88ca04e2cd156d108b1'; Target=$source},
  @{Repo='ggml'; Ref=$ggml; Sha='1202332d90611bad7ae695ae53dbf7b5514ee255ad39446a56f13cbdb89dc630'; Target=(Join-Path $source 'ggml')}
)
foreach ($item in $fetches) {
    $archive = Join-Path $archiveDir "$($item.Repo)-$($item.Ref).tar.gz"
    if (!(Test-Path -LiteralPath $archive)) {
        curl.exe --fail --location --output $archive "https://codeload.github.com/leejet/$($item.Repo)/tar.gz/$($item.Ref)"
        if ($LASTEXITCODE) { throw "Source download failed for $($item.Repo)" }
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $item.Sha) { throw "Unexpected SHA-256 for $archive" }
    New-Item -ItemType Directory -Path $item.Target -Force | Out-Null
    tar.exe -xzf $archive -C $item.Target --strip-components=1
    if ($LASTEXITCODE) { throw "Source extraction failed for $archive" }
}

pwsh -NoProfile -File .\scripts\images\build-cuda.ps1
```

On SYMON, the qualified compiler is also available under `build/sample-msvc-layout/VC/Tools/MSVC/14.44.35207`. Use `-MsvcRoot` with its absolute path if the Visual Studio toolset selector does not expose that build. Use `-VisualStudio` for a different Visual Studio install. The executable is `build/image-runtime-cuda/bin/sd-cli.exe`. Studio loads CUDA DLLs from `envs/cuda-13.5/Library/bin` and selects CUDA0 for both model weights and computation.

## Place the checkpoint

Use the retained `sd_xl_base_1.0.safetensors` from the project or the exact pinned publisher file above. Check the license before acquiring or distributing the checkpoint. Reuse an existing valid copy. Keep it under Studio's ignored `models/incoming` folder.

```powershell
$source = 'C:\path\to\existing\sd_xl_base_1.0.safetensors'
$target = Join-Path $PWD 'models\incoming\sd_xl_base_1.0.safetensors'
$sha = '31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b'
if (!(Test-Path -LiteralPath $target)) {
    if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne $sha) { throw 'Checkpoint hash mismatch.' }
    Copy-Item -LiteralPath $source -Destination $target
}
if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $sha) { throw 'Checkpoint hash mismatch.' }
git check-ignore -- $target
```

For a machine without a retained copy, acquire the exact publisher file using the same `$target` and `$sha` from above:

```powershell
if (!(Test-Path -LiteralPath $target)) {
    $part = "$target.part"
    if (Test-Path -LiteralPath $part) { throw 'Move the previous partial file aside before downloading.' }
    $url = 'https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/462165984030d82259a11f4367a4eed129e94a7b/sd_xl_base_1.0.safetensors'
    curl.exe --fail --location --output $part $url
    if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -ne $sha) {
        throw 'Checkpoint download or SHA-256 verification failed.'
    }
    Move-Item -LiteralPath $part -Destination $target
}
```

The chat GGUF is a separate file with its own pin.

## Launch, test, and stop

Stop your own chat launcher with **Ctrl+C** before switching. The pinned chat model and image model are qualified as separate GPU workloads on this card.

```powershell
.\.venv\Scripts\python.exe -B studio.py launch-images
```

Open [Images](http://127.0.0.1:8765/#images). Enter a prompt, select a size, and click **Generate image**. For **Image to image**, select a PNG or JPEG up to 4 MiB and 2048 pixels per side. Studio validates and normalizes the source locally. Only completed PNGs are retained under `%LOCALAPPDATA%\SymonStudio\data\images`. Keep that folder outside Git and synced storage.

`GET /api/images/status` reports whether image mode is enabled and its artifacts are in place. `POST /api/images` accepts JSON with `mode`, `prompt`, and an optional square `size` of `512`, `768`, or `1024`. Image-to-image also takes Base64 PNG or JPEG data in `image` and optional `strength` from `0.1` to `0.95`. An optional numeric `seed` controls reproducibility. The result includes the model, pin, device, dimensions, seed and URL of the local PNG.

From a second PowerShell session in the same checkout:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B .\tests\live_images.py --evidence .\reports\images-acceptance
```

The live test accepts only real CUDA results. It checks invalid input, renders one 512 × 512 image in each mode, verifies both PNGs, and records seed, SHA-256, runtime, driver, and sampled VRAM in `receipt.json`. Use a new ignored output directory on repeat runs. Ctrl+C in the image launcher releases the Studio listener. For rollback, launch `studio.py launch` as usual. The image runtime and checkpoint are optional local files. Removing them does not remove saved conversations or generated PNGs.
