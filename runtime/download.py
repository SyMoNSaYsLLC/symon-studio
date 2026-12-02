"""Download official artifacts into per-user storage and verify before publication."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import zipfile
from urllib.request import Request, urlopen

from .config import ARCHIVES, BIN, BUILD, HOME, MODEL_BYTES, MODEL_SHA, MODEL_URL, model_digest, model_path


def verify(path, digest):
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != digest:
        raise ValueError(f"SHA-256 mismatch for {path}. Move the damaged file aside and retry.")


def fetch_range(path, start, stop):
    req = Request(MODEL_URL, headers={"Range": f"bytes={start}-{stop}"})
    for attempt in range(4):
        try:
            with urlopen(req, timeout=90) as src, path.open("r+b") as out:
                if src.status != 206 or src.headers.get("Content-Range") != f"bytes {start}-{stop}/{MODEL_BYTES}":
                    raise ValueError("Publisher did not return the requested GGUF range.")
                out.seek(start)
                left = stop - start + 1
                while left:
                    block = src.read(min(left, 1024 * 1024))
                    if not block:
                        raise OSError("Incomplete GGUF range")
                    out.write(block)
                    left -= len(block)
            return
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def model():
    dest = model_path()
    if dest.exists():
        verify(dest, model_digest(dest))
        print(f"Verified existing GGUF at {dest}")
        return
    if os.environ.get("SYMON_MODEL_FILE"):
        raise ValueError("Existing GGUF override does not exist.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(dest.parent).free < MODEL_BYTES + 256 * 1024**2:
        raise ValueError("Allow 12 GiB free on the model drive.")
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".gguf-") as tmp:
        stage = Path(tmp) / dest.name
        with stage.open("wb") as out:
            out.truncate(MODEL_BYTES)
        span = 32 * 1024**2
        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs = [pool.submit(fetch_range, stage, offset, min(offset + span, MODEL_BYTES) - 1)
                    for offset in range(0, MODEL_BYTES, span)]
            for n, job in enumerate(as_completed(jobs), 1):
                job.result()
                if n % 32 == 0:
                    print(f"GGUF {n}/{len(jobs)} parts", flush=True)
        verify(stage, MODEL_SHA)
        try:
            stage.rename(dest)  # Windows rename cannot replace an existing file.
        except FileExistsError:
            verify(dest, MODEL_SHA)
    print(f"Downloaded {dest}\nSHA-256 {MODEL_SHA}")


def runtime():
    cache = HOME / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    BIN.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BIN.parent) as tmp:
        staged = Path(tmp) / "bin"
        for name, digest in ARCHIVES.items():
            archive = cache / name
            if not archive.exists():
                part = Path(tmp) / name
                url = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/{name}"
                subprocess.run(["curl.exe", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                                "--retry", "3", "-o", str(part), url], check=True)
                verify(part, digest)
                try:
                    part.rename(archive)
                except FileExistsError:
                    pass
            verify(archive, digest)
            with zipfile.ZipFile(archive) as z:
                z.extractall(staged)
        if not BIN.exists():
            try:
                staged.rename(BIN)
            except FileExistsError:
                pass
        if staged.exists():
            # Catch an incomplete or modified prior installation before launch.
            for f in staged.rglob("*"):
                if f.is_file():
                    with f.open("rb") as src:
                        verify(BIN / f.relative_to(staged), hashlib.file_digest(src, "sha256").hexdigest())
    print(f"Verified Windows CUDA runtime {BUILD} at {BIN}")
