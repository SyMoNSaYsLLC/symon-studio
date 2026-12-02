"""Read-only CUDA portability review using reported facts; no probes or execution."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GPUProfile(BaseModel):
    """Host or device facts supplied by the caller; leave unknown values unset."""
    model_config = ConfigDict(extra="forbid")
    gpu: str = Field(min_length=1, max_length=100)
    compute_capability: str | None = Field(default=None, pattern=r"^[0-9]{1,2}\.[0-9]$")
    os: str | None = Field(default=None, max_length=40)
    driver: str | None = Field(default=None, max_length=50)
    runtime: str | None = Field(default=None, max_length=50)
    vram_gib: float | None = Field(default=None, gt=0, le=100000)
    memory_bandwidth_gbps: float | None = Field(default=None, gt=0, le=1000000)
    evidence: str | None = Field(default=None, max_length=200)


SOURCE = "https://docs.nvidia.com/cuda/cuda-programming-guide/05-appendices/compute-capabilities.html"
COMPAT = "https://docs.nvidia.com/cuda/blackwell-compatibility-guide/index.html"

CHECKS = {
    "general": "On the target, run a representative workload; compare output correctness, GPU execution, and peak VRAM before comparing performance.",
    "inference": "Hold the model/checksum, quantization, context, batch, backend and offload settings constant. Test GPU offload, peak VRAM and tokens/s; do not infer throughput from which architecture target builds.",
    "custom_kernel": "Verify build targets and dependency libraries, compare reference outputs within declared tolerances, then profile occupancy, register and shared-memory usage on each target.",
    "build": "Check OS/CPU ABI, driver/runtime compatibility, and embedded cubin or PTX code. Run a clean build or a minimal GPU launch on the target.",
}


def review(source: GPUProfile, target: GPUProfile,
           workload: Literal["general","inference","custom_kernel","build"] = "general") -> dict:
    same, differences, missing = [], [], []
    for key in ("compute_capability", "os", "driver", "runtime", "vram_gib", "memory_bandwidth_gbps"):
        a, b = getattr(source, key), getattr(target, key)
        if a is None or b is None:
            missing.append({"field": key, "missing_on": [x for x, v in (("source",a),("target",b)) if v is None]})
            continue
        row = {"field": key, "source": a, "target": b}
        if isinstance(a, str) and isinstance(b, str):
            equal = a.strip().casefold() == b.strip().casefold()
        else:
            equal = a == b
        (same if equal else differences).append(row)
    a, b = source.compute_capability, target.compute_capability
    if a and b and a == b:
        meaning = "Same reported compute capability. An ordinary CUDA architecture target is shared; this alone does not prove binary, library, or workload portability."
    elif a and b:
        meaning = "Different reported compute capabilities. Inspect the actual binary cubin/PTX or build configuration and verify feature-specific targets; a rebuild may be needed."
    else:
        meaning = "Compute capability not established for both devices. Verify it before drawing a CUDA architecture conclusion."
    notes = [meaning,
             "Verify the actual application binary and dependencies. Check OS/CPU ABI, required drivers, runtime and feature-specific prerequisites separately.",
             "VRAM capacity, available VRAM, bandwidth and throughput are separate. Equal capacity does not guarantee identical memory headroom or performance."]
    return {"source_gpu":source.gpu, "target_gpu":target.gpu, "workload":workload,
            "same_reported":same, "different_reported":differences, "unknown":missing,
            "assessment":notes, "target_test":CHECKS[workload],
            "evidence":{"source":source.evidence,"target":target.evidence,
                         "status":"Caller-supplied facts; no target execution or compatibility guarantee."},
            "references":[SOURCE, COMPAT]}
