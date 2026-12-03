"""Reviewed local model profiles. Selection never downloads or executes model-supplied code."""
from dataclasses import dataclass
from functools import cache
import json
import os
import re
from pathlib import Path

from .config import ALIAS, BIN, ROOT, checked_model_path, model_digest, model_path
from .download import verify as verify_file
from .gpu import check_model

IMAGE_ID = "symon-image-1.0"
TEMPLATE_ROOT = Path(__file__).resolve().parent / "templates"


@dataclass(frozen=True)
class Artifact:
    path: str
    sha256: str
    bytes: int

    def __post_init__(self):
        if not isinstance(self.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.sha256) or self.bytes <= 0:
            raise ValueError("Each model artifact requires its byte size and a full SHA-256 pin.")


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    runtime: str
    tool_policy: str
    artifacts: tuple[Artifact, ...]
    source: str | None = None
    revision: str | None = None
    license: str | None = None
    model_card: str | None = None
    context: int | None = None
    modes: tuple[str, ...] = ()
    reason: str | None = None
    branded: Artifact | None = None
    chat_template: str | None = None
    chat_template_sha256: str | None = None

    @property
    def accepts_image(self) -> bool:
        return "image-to-text" in self.modes


@cache
def list_profiles() -> tuple[Profile, ...]:
    rows = json.loads(Path(__file__).with_name("model-profiles.json").read_text(encoding="utf-8"))
    for row in rows:
        row["artifacts"] = tuple(Artifact(**a) for a in row["artifacts"])
        row["modes"] = tuple(row.get("modes", ()))
        if "branded" in row:
            row["branded"] = Artifact(**row["branded"])
    return tuple(Profile(**row) for row in rows)


def get_profile(profile_id: str = ALIAS) -> Profile:
    for profile in list_profiles():
        if profile.id == profile_id:
            return profile
    raise ValueError(f"Unknown Studio profile: {profile_id}")


def artifact_paths(profile: Profile) -> tuple[Path, ...]:
    """Calculate paths for an explicit install or launch without reading model bytes."""
    if profile.reason:
        raise ValueError(profile.reason)
    if profile.id == ALIAS:
        return (model_path(),)
    root = Path(os.environ.get("SYMON_MODEL_DIR", ROOT / "models")).expanduser()
    return tuple(checked_model_path(root, artifact.path) for artifact in profile.artifacts)


def resolve_artifacts(profile: Profile, *, verify: bool = True) -> tuple[Path, ...]:
    """Verify every required file in manifest order. llama.cpp opens the first shard."""
    paths = artifact_paths(profile)
    if profile.accepts_image and (len(paths) != 2 or not paths[1].name.startswith("mmproj-")):
        raise ValueError("Vision profiles require the model followed by its pinned multimodal projector.")
    artifacts = profile.artifacts
    if profile.id == ALIAS and profile.branded and paths[0].name.lower() == profile.branded.path.lower():
        artifacts = (profile.branded,)
    for path, pin in zip(paths, artifacts, strict=True):
        if not path.is_file():
            raise ValueError(f"Missing {profile.id} artifact: {path.name}")
        if path.stat().st_size != pin.bytes:
            raise ValueError(f"Incorrect file size for {profile.id}: {path.name}")
        if verify:
            if profile.runtime == "llama.cpp":
                if profile.id == ALIAS and pin.sha256 != model_digest(path):
                    raise ValueError("Default profile must retain the established Studio 20B checksum.")
                check_model(path, pin.sha256)
            else:
                verify_file(path, pin.sha256)
    return paths


def verified_chat_template(profile: Profile) -> Path | None:
    """Allow only repository-owned, hash-pinned templates inside runtime/templates."""
    if profile.chat_template is None and profile.chat_template_sha256 is None:
        return None
    name = profile.chat_template or ""
    digest = profile.chat_template_sha256 or ""
    if (profile.runtime != "llama.cpp" or not re.fullmatch(r"templates/[a-z0-9-]+\.jinja", name)
            or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        raise ValueError("Invalid chat template path or SHA-256 pin.")
    path = TEMPLATE_ROOT / name.split("/")[1]
    if path.resolve() != path or not path.is_file():
        raise ValueError("Missing or linked local chat template for " + profile.id)
    verify_file(path, digest)
    return path


def availability(profile: Profile) -> str | None:
    """Cheap file-presence and size check for the selector. Launch always verifies hashes."""
    try:
        resolve_artifacts(profile, verify=False)
        verified_chat_template(profile)
    except (OSError, ValueError) as exc:
        return str(exc)
    if profile.runtime == "llama.cpp" and not (BIN / "llama-server.exe").is_file():
        return "The pinned Windows CUDA runtime is missing. Run studio.py download-runtime."
    return None
