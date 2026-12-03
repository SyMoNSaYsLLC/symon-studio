"""Measure the same GPT-OSS 20B case against the active native or hybrid engine."""
import argparse
from datetime import UTC, datetime
import json
from pathlib import Path, PurePosixPath
import re
from statistics import median
import subprocess
from time import perf_counter

import httpx

from runtime.config import ALIAS, BRANDED_MODEL_SHA, ROOT, model_digest
from runtime.gpu import GPU
from runtime.hybrid_engine import CONTEXT_20B, ENGINE, runtime_capacity
from runtime.profiles import get_profile, resolve_artifacts
from tests.live_targets import TARGETS, hybrid_evidence


PROMPT = "List the first twelve positive multiples of seven in order. Reply with only the twelve comma-separated integers."
BODY = {"model": ALIAS, "messages": [{"role": "user", "content": PROMPT}], "temperature": 0,
        "seed": 42, "top_k": 1, "top_p": 1, "max_tokens": 256, "stream": True,
        "stream_options": {"include_usage": True}, "cache_prompt": False}


def mounted_file(path):
    return str(PurePosixPath("/mnt", path.drive[:1].lower(), *path.parts[1:]))


def qualify(backend, file, health, catalog, props, context=4096):
    if model_digest(file) != BRANDED_MODEL_SHA:
        raise ValueError("Select the pinned branded 20B GGUF for both sides of this comparison.")
    gpu = health.get("gpu") or {}
    if (health.get("status") != "ready" or health.get("model") != ALIAS or gpu.get("device") != GPU
            or gpu.get("layers") != [25, 25] or gpu.get("context") != context
            or any(gpu.get("buffers_mib", {}).get(kind, 0) <= 0 for kind in ("model", "kv", "compute"))
            or [row["id"] for row in catalog.get("data", [])] != [ALIAS]):
        raise ValueError("Studio and the model endpoint must agree on the 20B alias and full CUDA evidence.")
    expected = str(file) if backend == "native" else mounted_file(file)
    capacity = runtime_capacity(props, context)
    if props.get("model_path") != expected:
        raise ValueError("The live model endpoint does not identify the selected GGUF path.")
    if backend == "wsl":
        hybrid_evidence(health, ALIAS)
        if gpu.get("model_sha256") != BRANDED_MODEL_SHA or gpu.get("model_path") != expected:
            raise ValueError("Hybrid Studio lacks verified Linux CUDA evidence for the matched artifact and ELF.")
    return {"gpu": gpu, "model_path": expected, "build": ENGINE if backend == "wsl" else props.get("build_info"),
            "model_sha256": model_digest(file), "engine_capacity": capacity}


def sample(client):
    start = perf_counter()
    first = first_token = finish = usage = timings = None
    pieces = []
    with client.stream("POST", "/v1/chat/completions", json=BODY) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            record = line[5:].strip()
            if record == "[DONE]":
                break
            chunk = json.loads(record)
            if chunk.get("error"):
                raise ValueError("The engine returned a streaming error.")
            usage = chunk.get("usage") or usage
            timings = chunk.get("timings") or timings
            for choice in chunk["choices"]:
                delta = choice["delta"]
                if first_token is None and any(delta.get(key) for key in ("reasoning_content", "reasoning", "content")):
                    first_token = perf_counter()
                if text := delta.get("content"):
                    if first is None:
                        first = perf_counter()
                    pieces.append(text)
                finish = choice.get("finish_reason") or finish
        else:
            raise ValueError("Stream ended without a done record.")
    elapsed = perf_counter() - start
    answer = "".join(pieces)
    if (finish != "stop" or first is None or not re.fullmatch(r"\s*\d+(?:\s*,\s*\d+){11}\s*", answer)
            or [int(x) for x in answer.split(",")] != list(range(7, 85, 7))):
        raise ValueError(f"Incomplete or incorrect answer: {answer!r}")
    if not usage or not usage.get("completion_tokens"):
        raise ValueError("The server omitted token usage required for comparison.")
    if (not timings or timings.get("cache_n") != 0 or usage.get("prompt_tokens_details", {}).get("cached_tokens") != 0
            or timings.get("prompt_n") != usage.get("prompt_tokens") or timings.get("predicted_n") != usage["completion_tokens"]):
        raise ValueError("The matched generation must process fresh input and report consistent token counts.")
    return {"answer": answer, "first_token_ms": round((first_token - start) * 1000, 2),
            "first_visible_ms": round((first - start) * 1000, 2), "elapsed_s": round(elapsed, 5),
            "usage": usage, "engine_timings": timings, "chunks": len(pieces),
            "end_to_end_tokens_s": round(usage["completion_tokens"] / elapsed, 2)}


def run(backend, directory, context=4096):
    studio_url, engine_url = TARGETS[backend]
    file, = resolve_artifacts(get_profile(ALIAS))
    with (httpx.Client(base_url=studio_url, timeout=10, trust_env=False) as studio,
          httpx.Client(base_url=engine_url, timeout=120, trust_env=False) as engine):
        health = studio.get("/health").raise_for_status().json()
        catalog = engine.get("/v1/models").raise_for_status().json()
        props = engine.get("/props").raise_for_status().json()
        proof = qualify(backend, file, health, catalog, props, context=context)
        report = {"started_utc": datetime.now(UTC).isoformat(), "backend": backend, "studio": studio_url,
                  "engine": engine_url, "proof": proof, "payload": BODY, "samples": []}
        fields = "timestamp,name,driver_version,memory.used,utilization.gpu"
        command = ["nvidia-smi", "-i", "0", f"--query-gpu={fields}", "--format=csv,noheader,nounits"]
        directory.mkdir(parents=True, exist_ok=False)
        csv = directory / "gpu.csv"
        with csv.open("wb") as out:
            idle_loaded = subprocess.check_output(command, text=True, timeout=10).strip()
            monitor = subprocess.Popen([*command, "-lms", "200"], stdout=out)
            try:
                report["warmup"] = sample(engine)
                for _ in range(3):
                    report["samples"].append(sample(engine))
                if monitor.poll() is not None:
                    raise RuntimeError("nvidia-smi exited during benchmark.")
            finally:
                if monitor.poll() is None:
                    monitor.terminate()
                monitor.wait(5)
        points = [row.split(",") for row in csv.read_text().splitlines()]
        report["loaded_before"] = idle_loaded
        report["loaded_after"] = subprocess.check_output(command, text=True, timeout=10).strip()
        report["peak_device_mib"] = max(int(p[3]) for p in points if len(p) == 5 and p[1].strip() == GPU)
        report["median_first_token_ms"] = median(p["first_token_ms"] for p in report["samples"])
        report["median_first_visible_ms"] = median(p["first_visible_ms"] for p in report["samples"])
        report["median_end_to_end_tokens_s"] = median(p["end_to_end_tokens_s"] for p in report["samples"])
        report["ended_utc"] = datetime.now(UTC).isoformat()
        (directory / "receipt.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{backend} PASS: {report['median_first_visible_ms']} ms median first visible text, "
          f"{report['median_end_to_end_tokens_s']} completion tokens/s end-to-end. {directory}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--backend", choices=TARGETS, required=True)
    cli.add_argument("--context", type=int, choices=CONTEXT_20B, default=4096, help="Expected live 20B context.")
    cli.add_argument("--evidence", required=True, type=Path)
    args = cli.parse_args()
    out = args.evidence.resolve()
    if not out.is_relative_to(ROOT / "reports") or out.exists():
        cli.error("Choose a fresh directory under reports/.")
    run(args.backend, out, args.context)
