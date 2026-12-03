"""Explicitly acquire the files pinned to an optional Studio profile on Windows."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from runtime.config import ALIAS
from runtime.download import verify
from runtime.profiles import artifact_paths, get_profile


def check(path, artifact):
    if path.stat().st_size != artifact.bytes:
        raise ValueError(f"Incorrect byte count for {path}. Inspect the file before retrying.")
    verify(path, artifact.sha256)


def acquire(profile_id):
    if profile_id == ALIAS:
        raise ValueError("Use studio.py download-model for the default upstream 20B model.")
    profile = get_profile(profile_id)
    paths = artifact_paths(profile)
    if not paths or not re.fullmatch(r"[a-f0-9]{40}", profile.revision or ""):
        raise ValueError("This profile has no downloadable pinned revision.")
    for path, artifact in zip(paths, profile.artifacts, strict=True):
        if path.exists():
            check(path, artifact)
            print(f"Verified existing {path}", flush=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(path.parent).free < artifact.bytes + 256 * 1024**2:
            raise ValueError(f"Insufficient space for {path.name}.")
        partial = path.with_name(path.name + ".part")
        url = f"https://huggingface.co/{profile.source}/resolve/{profile.revision}/{quote(path.name)}"
        with partial.open("xb") as output:
            subprocess.run(["curl.exe", "-q", "--fail", "--location", "--retry", "2",
                            "--proto", "=https", "--proto-redir", "=https", "--max-filesize", str(artifact.bytes),
                            "--output", "-", url], stdout=output, check=True)
        check(partial, artifact)
        if os.name == "nt":
            partial.rename(path)  # Windows refuses to overwrite a destination created concurrently.
        else:
            os.link(partial, path)
            partial.unlink()
        print(f"Verified {path}  SHA-256 {artifact.sha256}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile")
    try:
        acquire(parser.parse_args().profile)
    except (OSError, ValueError, subprocess.CalledProcessError) as failure:
        raise SystemExit(str(failure)) from None
