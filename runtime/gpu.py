"""CUDA evidence gates adapted from the Studio bundle's llama/launch.py."""
import hashlib
import os
import re
import threading
from pathlib import Path

CUDA_NAME = re.compile(r"CUDA\d+\Z")
DEVICE_ROW = re.compile(r"^\s*(CUDA\d+):\s+(.+)$", re.MULTILINE)
GPU_LAYERS = re.compile(r"\boffloaded\s+(\d+)\s*/\s*(\d+)\s+layers?\s+to\s+GPU\b", re.I)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PROJECTOR_BACKEND = re.compile(r"\b(?:mtmd_backends: using |clip_ctx: CLIP using )(CUDA\d+|CPU) backend\s*$")
HOST_KV_BUFFER = re.compile(
    r"\b(?:CPU(?:_Mapped)?|CUDA_Host)\s+KV buffer size\s*=\s*([0-9]+(?:\.[0-9]+)?)\s+MiB", re.I
)
GPU = "NVIDIA GeForce RTX 5070 Ti"


class LaunchError(RuntimeError):
    """The pinned local runtime could not be verified."""


def child_env(source=None) -> dict[str, str]:
    # Explicit CLI settings must not be overridden by shell or service settings,
    # especially model URLs, tools, tunnels, logs, offloads or proxy routes.
    source = os.environ if source is None else source
    return {
        k: v for k, v in source.items()
        if not k.startswith(("LLAMA_", "GGML_", "MTMD_", "HF_")) and k not in {"HUGGING_FACE_HUB_TOKEN"}
    }


def check_model(path: Path, expected: str | None) -> None:
    if not path.is_file() or path.suffix.lower() != ".gguf":
        raise LaunchError("provide an existing local .gguf file")
    if expected is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise LaunchError("--model-sha256 must be 64 hex characters")
    with path.open("rb") as f:
        if f.read(4) != b"GGUF":
            raise LaunchError("model does not have the GGUF header")
        if expected is not None:
            f.seek(0)
            if hashlib.file_digest(f, "sha256").hexdigest() != expected.lower():
                raise LaunchError("model SHA-256 did not match the expected digest")


def gpu_matches(description: str, expected: str) -> bool:
    return bool(re.match(re.escape(expected) + r"(?:\s*[(,]|\s*$)", description.strip(), re.I))


def projector_backend(line: str) -> str | None:
    match = PROJECTOR_BACKEND.search(ANSI.sub("", line))
    return match[1] if match else None


def select_gpu(device_list: str, device: str, expected: str) -> None:
    if not CUDA_NAME.fullmatch(device):
        raise LaunchError("--device must name a single CUDA device such as CUDA0")
    if not expected or not expected.lower().startswith("nvidia "):
        raise LaunchError("--gpu-match must identify an NVIDIA GPU")
    rows = dict(DEVICE_ROW.findall(ANSI.sub("", device_list)))
    found = rows.get(device, "")
    if not gpu_matches(found, expected):
        raise LaunchError(
            f"{device} did not report {expected!r}; found {found or 'no matching CUDA row'!r}. "
            "Check the CUDA build, driver, and device visibility."
        )


class Evidence:
    def __init__(self, device: str, gpu: str):
        self.device = device
        self.gpu = gpu
        self.selected = False
        self.projector_cuda = threading.Event()
        self.layers = None
        self.cuda_buffers: dict[str, float] = {}
        self.kv_banks_mib: list[float] = []
        self.cpu_kv_mib = 0.0
        self._cuda_buffer = re.compile(
            r"\b" + re.escape(device) + r"\s+(model|compute|KV) buffer size\s*=\s*([0-9]+(?:\.[0-9]+)?)\s+MiB", re.I
        )
        self._lock = threading.Lock()

    def observe(self, raw_line: str) -> None:
        line = ANSI.sub("", raw_line)
        with self._lock:
            if projector_backend(line) == self.device:
                self.projector_cuda.set()
            matched = re.search(
                r"\busing device\s+" + re.escape(self.device) + r"\s*\(([^)]+)\)",
                line, re.I,
            )
            if matched and gpu_matches(matched[1], self.gpu):
                self.selected = True
            if match := GPU_LAYERS.search(line):
                self.layers = int(match[1]), int(match[2])
            if match := HOST_KV_BUFFER.search(line):
                self.cpu_kv_mib += float(match[1])
            if match := self._cuda_buffer.search(line):
                prefix = "projector_" if any(tag in line for tag in ("mtmd_context:", "reserve_compute_meta:")) else ""
                key = prefix + match[1].lower()
                size = float(match[2])
                # GPT-OSS allocates its full-attention and sliding-window KV buffers separately.
                if match[1].lower() == "kv":
                    if not prefix:
                        self.kv_banks_mib.append(size)
                    size += self.cuda_buffers.get(key, 0.0)
                self.cuda_buffers[key] = size

    def snapshot(self) -> tuple[bool, tuple[int, int] | None]:
        with self._lock:
            return self.selected, self.layers


    def missing_cuda_buffers(self) -> list[str]:
        with self._lock:
            return [name for name in ("model", "compute", "kv") if self.cuda_buffers.get(name, 0) <= 0]
