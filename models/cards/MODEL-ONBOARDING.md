# Add a model to Symon Studio

The current Symon 20B is a pinned ggml-org MXFP4 GGUF with separate Symon display metadata. It was already converted and quantized when acquired. This workflow is for building or qualifying the *next* model.

## Choose the starting format and runtime

| Starting artifact | Recommended route |
| --- | --- |
| BF16/FP16/FP32 Hugging Face Safetensors | For a supported llama.cpp architecture: convert to a high-precision GGUF, then quantize that GGUF. Keep the intermediate until evaluation passes. |
| Existing high-precision GGUF | Verify source and hash, run the baseline, then quantize directly if needed. |
| Existing quantized GGUF | Verify source and hash and test it unchanged. Avoid re-quantization by default. |
| Native MXFP4 checkpoint | Use the model family's supported converter or verified GGUF. Preserve the native tensor formats where supported. MXFP4, NVFP4, and GGUF K-quants are not interchangeable. |
| GPTQ, AWQ, NVFP4, FP8 checkpoint | Prefer a loader that supports that exact format, model, platform, and GPU. If GGUF is required and conversion is unsupported, acquire the original higher-precision source instead. |
| LoRA adapter | Pin the matching base and adapter independently; load with a supported runtime or merge deliberately before quantization. An adapter alone is not a model. |
| Multimodal model | Qualify the supported model and any required separate projector/encoder; test the intended modality. |

For Studio chat, prioritize the instruct variant, correct tokenizer and chat template, and proven tool calling. For your 16 GiB GPU, start with a quality-first Q5_K_M candidate and a smaller Q4_K_M comparator where both are supported; optionally include Q8_0 if memory allows. Model size on disk is not total VRAM: allow for KV cache, runtime buffers and desktop use.

## Acquire an exact revision

Keep weights and logs outside Git. Record source repository, exact commit, variant, all checkpoint files and SHA-256, license/notices, runtime revision, commands, created artifacts, and final acceptance results. Pick a new candidate ID each run.

~~~powershell
$Id = 'candidate-01'
$Source = "S:\SymonStudio\models\incoming\$Id"
$Work = "S:\SymonStudio\models\work\$Id"
$Evidence = "S:\SymonStudio\reports\models\$Id"
New-Item -ItemType Directory -Force -Path $Source,$Work,$Evidence | Out-Null
hf download 'OWNER/REPOSITORY' --revision 'FULL_HF_COMMIT_SHA' --local-dir $Source
if ($LASTEXITCODE) { throw 'Checkpoint download failed' }
Get-ChildItem -LiteralPath $Source -File -Recurse |
    Get-FileHash -Algorithm SHA256 |
    Export-Csv -NoTypeInformation -LiteralPath (Join-Path $Evidence 'source-sha256.csv')
~~~

Before downloading, fill in the model and commit, confirm architecture support, license and storage/RAM headroom, and use Hugging Face CLI from your isolated converter environment. Keep shards, index, config, tokenizer and chat template together; compare publisher hashes where available. Do not paste tokens into Git or logs.

## Convert once, quantize from the same high-precision GGUF

Use an isolated Python environment compatible with the pinned converter requirements. Leave the Studio .venv untouched. Replace the Python path below. This example starts with a BF16 checkpoint. For FP16, use f16 and rename the intermediate; choose an appropriate baseline for other source precision.

~~~powershell
$Python = 'C:\PATH\TO\CONVERTER-VENV\Scripts\python.exe'
$Llama = 'S:\SymonStudio\src\llama-cuda-qualification-04586184'
if ((git -C $Llama rev-parse HEAD) -ne '04586184cedb8802623b81e025355f4fa1b0050f') {
    throw 'Unexpected llama.cpp revision'
}
$Quant = Join-Path $env:LOCALAPPDATA 'SymonStudio\runtime\b12909\llama-quantize.exe'
$Base = Join-Path $Work "$Id-BF16.gguf"
$Q5 = Join-Path $Work "$Id-Q5_K_M.gguf"
$Q4 = Join-Path $Work "$Id-Q4_K_M.gguf"
foreach ($f in $Base,$Q5,$Q4) {
    if (Test-Path -LiteralPath $f) { throw "Use a fresh output path: $f" }
}
& $Python -m pip install -r (Join-Path $Llama 'requirements\requirements-convert_hf_to_gguf.txt')
if ($LASTEXITCODE) { throw 'Converter dependencies failed' }
& $Python (Join-Path $Llama 'convert_hf_to_gguf.py') $Source --outfile $Base --outtype bf16
if ($LASTEXITCODE) { throw 'Unsupported checkpoint or conversion failure' }
& $Quant $Base $Q5 Q5_K_M
if ($LASTEXITCODE) { throw 'Q5 quantization failed' }
& $Quant $Base $Q4 Q4_K_M
if ($LASTEXITCODE) { throw 'Q4 quantization failed' }
Get-FileHash -LiteralPath $Base,$Q5,$Q4,$Quant -Algorithm SHA256 |
    Export-Csv -NoTypeInformation -LiteralPath (Join-Path $Evidence 'build-sha256.csv')
~~~

Do not chain Q5 into Q4. Optional importance-matrix quantization needs representative, permitted calibration data and a recorded matrix/hash; check the pinned build's help for supported flags and types. Keep product alias and branding separate from training and quantization claims.

## Qualify and promote

1. Inspect architecture, tensor inventory, quantization, tokenizer and chat template. For metadata-only branding, require a byte-identical tensor payload rather than just matching tensor counts.
2. Run each candidate alone on IPv4 loopback with the same runtime, GPU settings and context. Save raw offload logs, peak VRAM and post-shutdown memory. Record first visible text latency and tokens/sec across repeated matched prompts.
3. Compare correctness against the source or high-precision baseline. Test the required chat template, structured output, and a real read-only MCP call where appropriate. A successful GPU load does not prove tool calling.
4. Record the winning artifact and checksum in a model card. Add its ordered artifacts, hashes, runtime, context and tool policy to the [profile manifest](../../runtime/model-profiles.json). Follow the [Windows profile runbook](../../docs/windows-model-profiles.md) to qualify the alias in Studio before enabling it for others.
5. Check the promoted candidate through Studio, preserve applicable notices, and leave the known-good Symon 20B available for rollback.

These are reusable instructions. No additional model was downloaded or quantized while preparing this guide.

- [Pinned llama.cpp converter](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/convert_hf_to_gguf.py)
- [Pinned quantizer source](https://github.com/ggml-org/llama.cpp/tree/04586184cedb8802623b81e025355f4fa1b0050f/tools/quantize)
- [Current Symon 20B model card](symon-1.0-20b.md)

<!-- repo-navigation -->
**Previous:** [model cards](README.md) · **Next:** [verify the candidate](../../tests/README.md) · [All routes](../../README.md#follow-the-project)
