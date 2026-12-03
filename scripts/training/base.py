"""The exact native Qwen checkpoint and inputs for the Symon adapter qualification."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE_ID = "Qwen/Qwen2.5-0.5B-Instruct"
REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
CONVERTER = "04586184cedb8802623b81e025355f4fa1b0050f"
DEFAULT_BASE = ROOT / "models/incoming/qwen25-05b-7ae5576"
ADAPTER_ALIAS = "symon-lora-lab"
FILES = {
    "model.safetensors": "fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe",
    "config.json": "18e18afcaccafade98daf13a54092927904649e1dd4eba8299ab717d5d94ff45",
    "generation_config.json": "e558847a8b4402616f1273797b015104dc266fe4b520056fca88823ba8f8ebe6",
    "merges.txt": "599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3",
    "tokenizer.json": "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
    "tokenizer_config.json": "5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583",
    "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    "LICENSE": "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e",
    "README.md": "b19c806a904db6dc878a0462e70b551f6b7ac78dfbb88c2eb966ca2b9109ae15",
}


def sha256(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify_base(directory):
    directory = Path(directory)
    unexpected = {path.name for path in directory.iterdir()} - set(FILES) - {".cache"}
    if unexpected:
        raise ValueError("Unexpected files in pinned base: " + ", ".join(sorted(unexpected)))
    for name, digest in FILES.items():
        path = directory / name
        if not path.is_file() or sha256(path) != digest:
            raise ValueError(f"Missing or incorrect pinned base file: {name}")
