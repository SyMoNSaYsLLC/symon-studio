"""Read the build machine's saved CUDA qualification evidence over local stdio."""
import hashlib
import ntpath
import re
import stat
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(Record):
    path: str = Field(min_length=1, max_length=240)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Check(Record):
    name: str = Field(min_length=1, max_length=100)
    toolkit: str = Field(min_length=1, max_length=100)
    status: Literal["passed", "failed", "blocked", "not_run"]
    finding: str = Field(min_length=1, max_length=1800)
    evidence: list[Evidence] = Field(max_length=10)


class Qualification(Record):
    schema_version: Literal[1]
    recorded_on: date
    machine: str = Field(min_length=1, max_length=100)
    gpu: str = Field(min_length=1, max_length=120)
    driver: str = Field(min_length=1, max_length=40)
    checks: list[Check] = Field(min_length=1, max_length=40)


# Links are references. The tool never opens a network connection.
REFERENCES = {
    "CUDA 13.0.3": "https://docs.nvidia.com/cuda/archive/13.0.3/cuda-toolkit-release-notes/index.html",
    "CUDA Samples v13.0": "https://github.com/NVIDIA/cuda-samples/releases/tag/v13.0",
    "Compute Sanitizer": "https://docs.nvidia.com/compute-sanitizer/ComputeSanitizer/index.html",
    "nvbandwidth": "https://github.com/NVIDIA/nvbandwidth",
    "Nsight Systems": "https://docs.nvidia.com/nsight-systems/UserGuide/",
    "Nsight Compute": "https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html",
}


def _file(root: Path, relative: str) -> Path:
    parts = relative.split("/")
    if any(not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_. -]*", part)
           or part.endswith((".", " ")) or ntpath.isreserved(part) for part in parts):
        raise ValueError("Invalid evidence path")
    path = root.joinpath(*parts)
    for entry in (*reversed(path.parents), path):
        mode = entry.lstat()
        if stat.S_ISLNK(mode.st_mode) or getattr(mode, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Evidence requires an ordinary local path")
    if not stat.S_ISREG(mode.st_mode):
        raise ValueError("Expected an evidence file")
    return path


def qualification_report(reports: Path) -> dict:
    """Read one fixed index. Return links and hashes without returning the files' contents."""
    result = {"kind": "saved_machine_evidence", "nvidia_documentation": REFERENCES, "checks": []}
    try:
        index = _file(reports, "cuda-qualification.json")
        with index.open("rb") as source:
            encoded = source.read(256 * 1024 + 1)
        if len(encoded) > 256 * 1024:
            raise ValueError("Index too large")
        record = Qualification.model_validate_json(encoded)
    except FileNotFoundError:
        return result | {"report_status": "unavailable"}
    except (OSError, ValueError):
        return result | {"report_status": "invalid"}

    checked = {}
    result.update(record.model_dump(mode="json", exclude={"checks"}), report_status="available")
    for row in record.checks:
        entry = row.model_dump(exclude={"evidence"})
        entry["recorded_status"] = row.status
        entry["evidence"] = []
        for proof in row.evidence:
            key = (proof.path, proof.sha256)
            if key not in checked:
                evidence = {"path": proof.path, "sha256": proof.sha256, "integrity": "unverified"}
                try:
                    path = _file(reports, proof.path)
                    # Index small logs/receipts; large profiler captures are referenced by those receipts.
                    if path.stat().st_size <= 4 * 1024 * 1024:
                        with path.open("rb") as src:
                            actual = hashlib.file_digest(src, "sha256").hexdigest()
                        if actual == proof.sha256:
                            evidence.update(integrity="matched", url=path.as_uri())
                except (OSError, ValueError):
                    pass
                checked[key] = evidence
            entry["evidence"].append(checked[key])
        if (row.status != "not_run" and not row.evidence) or any(
                e["integrity"] != "matched" for e in entry["evidence"]):
            entry["status"] = "unverified"
        result["checks"].append(entry)
    return result
