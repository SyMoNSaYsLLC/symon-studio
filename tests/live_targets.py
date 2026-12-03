"""Fixed loopback targets for acceptance against an already running Studio."""
import math
from pathlib import PurePosixPath
import re

from runtime import hybrid_engine as engine
from runtime.config import ALIAS, MODEL_API, STUDIO_URL
from runtime.gpu import GPU
from runtime.hybrid_studio import check_kv_banks

TARGETS = {
    "native": (STUDIO_URL, MODEL_API),
    "wsl": ("http://127.0.0.1:18765", "http://127.0.0.1:18091"),
}


def hybrid_evidence(health, alias):
    """Validate the evidence published by the Windows host after its signed WSL challenge."""
    proof = health.get("gpu") or {}
    if health.get("status") != "ready" or health.get("model") != alias or alias not in engine.ALIASES:
        raise ValueError("Hybrid Studio must be ready with the expected model.")
    variants = (False, True) if alias == ALIAS else (False,)
    layer_count = 33 if alias == engine.VISION else 25
    buffers = proof.get("buffers_mib") or {}
    context = proof.get("context")
    if type(context) is not int:
        raise ValueError("Hybrid Studio did not report its measured context.")
    engine.profile_context(alias, context)
    if context != engine.profile_context(alias):
        if (type(proof.get("slots")) is not int or proof["slots"] != 1
                or type(proof.get("batch")) is not int or proof["batch"] != engine.BATCH_20B
                or type(proof.get("ubatch")) is not int or proof["ubatch"] not in engine.UBATCH_20B):
            raise ValueError("Hybrid Studio did not attest single-slot capacity and tuned batching.")
        check_kv_banks(proof)
    if (proof.get("os") != "linux" or proof.get("backend") != engine.ENGINE
            or proof.get("runtime_sha256") != engine.BINARY_SHA or proof.get("device") != GPU
            or proof.get("gpu_ok") is not True or proof.get("completion_verified") is not True
            or not re.fullmatch("[0-9a-f]{32}", str(proof.get("run_id")))
            or not PurePosixPath(str(proof.get("model_path"))).is_absolute()
            or proof.get("layers") != [layer_count, layer_count]
            or any(type(buffers.get(k)) not in (float, int) or not math.isfinite(buffers[k]) or buffers[k] <= 0
                   for k in ("model", "kv", "compute"))
            or not any(all(proof.get(k) == v for k, v in engine.pins(alias, upstream).items()) for upstream in variants)):
        raise ValueError("Missing or incorrect Linux runtime, file pins, session or CUDA evidence.")
    if alias == engine.VISION and (health.get("accepts_image") is not True or proof.get("projector_device") != "CUDA0"):
        raise ValueError("The Linux vision projector must be active on CUDA0.")
    if alias in (engine.LORA, engine.BASE) and proof.get("adapter_loaded") is not (alias == engine.LORA):
        raise ValueError("Incorrect Linux adapter state.")
    return proof
