from pathlib import Path
import os
import subprocess

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ["LOCALAPPDATA"]) / "SymonStudio" if os.name == "nt" else Path("/var/lib/symon")
BUILD = "b12909"
ALIAS = "symon-1.0-20b"
CONTEXT_20B = (4096, 32768, 65536, 98304, 114688, 122880, 131072)
MODEL_NAME = "gpt-oss-20b-MXFP4.gguf"
REVISION = "41e8a94d15d62070b36cf4553a0250717ecf46b8"
MODEL_SHA = "27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901"
BRANDED_MODEL_NAME = "symon-1.0-20b-MXFP4.gguf"
BRANDED_MODEL_SHA = "aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9"
MODEL_BYTES = 12_109_566_624
MODEL_URL = f"https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/resolve/{REVISION}/{MODEL_NAME}"
ARCHIVES = {
    f"llama-{BUILD}-bin-win-cuda-13.5-x64.zip": "c6f4cb461c32fa43694f23dccc6b1300beab1d9ca141b2ff584c6fe97e949fb6",
    "cudart-llama-bin-win-cuda-13.5-x64.zip": "c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba",
}
BIN = HOME / "runtime" / BUILD
HOST = "127.0.0.1"
MODEL_PORT = 8091
STUDIO_PORT = 8765
MODEL_API = f"http://{HOST}:{MODEL_PORT}"
STUDIO_URL = f"http://{HOST}:{STUDIO_PORT}"


def model_digest(path: Path) -> str:
    if path.name.lower() == BRANDED_MODEL_NAME.lower():
        return BRANDED_MODEL_SHA
    return MODEL_SHA


def checked_model_path(root: Path, relative: str) -> Path:
    """Resolve a model path under an approved unsynced local root (also used before download)."""
    if not root.is_absolute() or str(root).startswith(("\\\\", "//")) or root.resolve() != root:
        raise ValueError("Choose an absolute local model directory without links or traversal.")
    parts = relative.split("/")
    if any(p in {"", ".", ".."} or ":" in p or "\\" in p for p in parts):
        raise ValueError("Artifact paths must be relative to the model directory.")
    candidate = root.joinpath(*parts)
    if candidate.resolve() != candidate or not candidate.is_relative_to(root):
        raise ValueError("Model artifacts cannot use links or escape the model directory.")

    managed = root == ROOT / "models" and (ROOT / ".git").exists()
    sync_roots = [
        Path(value).resolve() for key, value in os.environ.items()
        if key.lower().startswith("onedrive") and value and Path(value).is_absolute()
    ]
    if ((candidate.is_relative_to(ROOT) and not managed)
            or any((p / ".git").exists() for p in candidate.parents if not (managed and p == ROOT))
            or any(candidate.is_relative_to(p) for p in sync_roots)
            or any(p.lower() in {"onedrive", "my drive", "dropbox", "google drive", "icloud drive"}
                   for p in candidate.parts)):
        raise ValueError("Choose an unsynced local model directory outside Git.")
    if managed:
        try:
            ignored = subprocess.run(
                ["git", "-C", str(ROOT), "check-ignore", "-q", "--", str(candidate)],
                capture_output=True, timeout=5,
            ).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ignored = False
        if not ignored:
            raise ValueError("The local model must be excluded from Git and not tracked.")
    return candidate


def model_path():
    override = os.environ.get("SYMON_MODEL_FILE")
    if override:
        file = Path(override).expanduser()
        if not file.is_absolute() or file.suffix.lower() != ".gguf":
            raise ValueError("SYMON_MODEL_FILE must point to an absolute local GGUF.")
        return checked_model_path(file.parent, file.name)
    root = Path(os.environ.get("SYMON_MODEL_DIR", HOME / "models")).expanduser()
    return checked_model_path(root, MODEL_NAME)
