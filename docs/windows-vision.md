# Symon Vision on Windows

`symon-vision-1.0` serves HuggingFaceTB's SmolVLM-500M-Instruct through llama.cpp b12909 and its multimodal image projector. The 500M model provides a compact still-image baseline on the RTX 5070 Ti. SymonSaysLLC supplies the Studio integration and local alias. HuggingFaceTB trained the model and ggml-org published the conversion, both under Apache 2.0. [Original model card](https://huggingface.co/HuggingFaceTB/SmolVLM-500M-Instruct/tree/753c1752602b5e739af7a7fa6947a635051897a3) · [Pinned GGUF files](https://huggingface.co/ggml-org/SmolVLM-500M-Instruct-GGUF/tree/72e986006ef53e37cdd3f6d4241c90b0f01df376) · [llama.cpp multimodal documentation](https://github.com/ggml-org/llama.cpp/blob/04586184cedb8802623b81e025355f4fa1b0050f/tools/mtmd/README.md)

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `SmolVLM-500M-Instruct-Q8_0.gguf` | 436,806,912 | `9d4612de6a42214499e301494a3ecc2be0abdd9de44e663bda63f1152fad1bf4` |
| `mmproj-SmolVLM-500M-Instruct-f16.gguf` | 199,468,800 | `4b2fca922e549e9b9608f4ba56f93565dd5220e935ba5570a2a864a0fcc988a6` |

Both files come from `ggml-org/SmolVLM-500M-Instruct-GGUF` at revision `72e986006ef53e37cdd3f6d4241c90b0f01df376`. They occupy 636,275,712 bytes in `incoming/smolvlm-500m` under the configured model directory. Allow 1 GiB free for acquisition.

## Launch and attach an image

From an installed Studio checkout in PowerShell, run these commands with the other GPU launcher stopped. Use the existing unsynced model drive or set `SYMON_MODEL_DIR` to its absolute path.

~~~powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install --require-hashes -r requirements-images-windows.txt
& $py -B scripts\models\download_profile.py symon-vision-1.0
& $py -B studio.py launch --profile symon-vision-1.0
~~~

Open [Studio chat](http://127.0.0.1:8765/), attach a single PNG or JPEG in the composer and ask about visible details. Studio accepts up to 4 MiB and 2,048 pixels per side. It applies orientation, strips metadata and fits the image within 512 × 512 while preserving its proportions. Pixels go directly to the local inference API. Saved conversations retain the question, an attachment marker and the answer. Reattach the file for a follow-up that needs to inspect the original. The vision profile has connector tools disabled.

The profile checks both GGUF hashes before launch, requests CUDA for the projector and requires the projector's own CUDA0 runtime log in addition to full layer offload. Ctrl+C in the launcher closes Studio and its model server. Use the [profile guide](windows-model-profiles.md) to switch back.

## Acceptance on SYMON, December 3, 2026

Three 216 × 216 fixtures received the same prompt. Changing only the pixels produced the corresponding answers blue, red and green. Headless Microsoft Edge independently uploaded a blue PNG through Studio's file picker, streamed the right answer, and reloaded the saved turn. Both listeners closed. This evaluates the local pixel path and simple color recognition. OCR, fine detail, complex scenes and other tasks need separate evaluations.

| Metric | Result |
| --- | --- |
| GPU and context | RTX 5070 Ti, 33/33 language layers, CUDA0 multimodal projector, 4,096 tokens |
| First text latency (blue / red / green) | 363.7 / 105.1 / 91.0 ms |
| End-to-end request time | 0.390 / 0.123 / 0.108 s |
| Whole-device VRAM before / sampled peak / after | 1,100 / 2,212 / 1,108 MiB |
| Studio startup, including file verification | 4.78 s |

Raw local evidence is in `reports/vision-qualification-20261203T133242Z`. To rerun the paired-pixel checks against an active vision profile, use a fresh file in the ignored reports directory. The check creates three local test conversations.

~~~powershell
.\.venv\Scripts\python.exe -B -m tests.live_vision --evidence ("reports/vision-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".json")
~~~
