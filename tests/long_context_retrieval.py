"""Retrieve a middle record from a 120k-token synthetic ledger on a qualified local 20B engine."""
import argparse
import csv
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import subprocess
import time

import httpx

from runtime.config import ALIAS, ROOT
from runtime.gpu import GPU
from runtime.profiles import get_profile, resolve_artifacts
from tests.benchmark_backends import qualify
from tests.live_targets import TARGETS, hybrid_evidence

CONTEXT = 131072
RECORDS = 7381
COLORS = ("ivory", "silver", "pine", "lilac", "orange", "gold", "pebble", "jade")
SHAPES = ("oval", "square", "round", "arc", "line", "wave", "cube", "point")
MARKER = "LANTERN-CYPRESS-7184"
GPU_FIELDS = ("timestamp", "name", "memory.used", "memory.total", "utilization.gpu",
              "temperature.gpu", "power.draw", "clocks.current.sm")


def ledger():
    rows = [
        f"Record {i:06d}: color {COLORS[i % 8]}, shape {SHAPES[(i // 8) % 8]}, batch {i // 11:05d}."
        for i in range(RECORDS)
    ]
    middle = RECORDS // 2
    rows[middle] = f"Record {middle:06d}: AUDIT-CHECKPOINT = {MARKER}."
    return ("Read the archive below. It has one AUDIT-CHECKPOINT entry.\n" + "\n".join(rows)
            + "\nEnd of archive. What is the AUDIT-CHECKPOINT value? Reply only with that exact value, without punctuation or explanation.")


def retrieve(client, prompt):
    body = {"model": ALIAS, "messages": [{"role": "user", "content": prompt}], "max_tokens": 128,
            "temperature": 0, "seed": 42, "top_k": 1, "cache_prompt": False, "stream": True,
            "stream_options": {"include_usage": True}, "reasoning_effort": "low"}
    first = visible = usage = timings = finish = None
    answer = []
    start = time.perf_counter()
    with client.stream("POST", "/v1/chat/completions", json=body) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            record = json.loads(payload)
            if record.get("error"):
                raise RuntimeError("Engine returned an error during long-context inference.")
            usage = record.get("usage") or usage
            timings = record.get("timings") or timings
            for choice in record.get("choices", []):
                delta = choice.get("delta", {})
                if first is None and any(delta.get(k) for k in ("content", "reasoning_content", "reasoning")):
                    first = time.perf_counter() - start
                if text := delta.get("content"):
                    if visible is None:
                        visible = time.perf_counter() - start
                    answer.append(text)
                finish = choice.get("finish_reason") or finish
        else:
            raise RuntimeError("Stream ended before [DONE].")
    actual = "".join(answer).strip()
    return {"response": actual, "exact": actual == MARKER, "finish": finish,
            "first_streamed_token_s": first, "first_visible_text_s": visible,
            "elapsed_s": time.perf_counter() - start, "usage": usage, "engine_timings": timings}


def gpu_samples(path):
    with path.open(encoding="utf-8", newline="") as data:
        rows = list(csv.DictReader(data, fieldnames=GPU_FIELDS, skipinitialspace=True))
    if not rows or any(r["name"] != GPU for r in rows):
        raise RuntimeError("Missing telemetry for the selected RTX.")
    return {"gpu_samples_count": len(rows), "peak_device_mib": max(int(r["memory.used"]) for r in rows),
            "peak_gpu_percent": max(int(r["utilization.gpu"]) for r in rows),
            "max_gpu_C": max(float(r["temperature.gpu"]) for r in rows)}


def check_retrieval(result, body_tokens=None):
    usage = result.get("usage") or {}
    timings = result.get("engine_timings") or {}
    count = usage.get("prompt_tokens", 0)
    generated = usage.get("completion_tokens", 0)
    if not result.get("exact") or result.get("finish") != "stop":
        raise ValueError("The streamed retrieval did not finish with the exact middle record.")
    if (not 118500 <= count <= 121500 or timings.get("prompt_n") != count
            or not 0 < generated <= 128 or timings.get("predicted_n") != generated):
        raise ValueError("The long-request usage and engine token counts failed validation.")
    if body_tokens is not None and abs(count - body_tokens) > 512:
        raise ValueError("The inference prompt differed materially from the tokenized ledger.")
    if usage.get("prompt_tokens_details", {}).get("cached_tokens") != 0 or timings.get("cache_n") != 0:
        raise ValueError("The two long-request cache counters must both report zero reused tokens.")


def run(backend, directory):
    studio_url, model_url = TARGETS[backend]
    model, = resolve_artifacts(get_profile(ALIAS))
    with (httpx.Client(base_url=studio_url, trust_env=False, timeout=15) as studio,
          httpx.Client(base_url=model_url, trust_env=False, timeout=httpx.Timeout(1800, connect=5)) as engine):
        health = studio.get("/health").raise_for_status().json()
        if backend == "wsl":
            hybrid_evidence(health, ALIAS)
        catalog = engine.get("/v1/models").raise_for_status().json()
        props = engine.get("/props").raise_for_status().json()
        proof = qualify(backend, model, health, catalog, props, context=CONTEXT)
        if props["default_generation_settings"]["n_ctx"] != CONTEXT or props["total_slots"] != 1:
            raise RuntimeError("The active engine must provide one full 131072-token slot.")
        prompt = ledger()
        tokens = engine.post("/tokenize", json={"content": prompt, "add_special": False}).raise_for_status().json()["tokens"]
        if not 118500 <= len(tokens) <= 121500:
            raise RuntimeError("The active tokenizer did not reproduce the 120k-token fixture.")
        directory.mkdir(parents=True, exist_ok=False)
        report = {"started_utc": datetime.now(UTC).isoformat(), "backend": backend,
                  "proof": proof, "records": RECORDS, "marker_at_row": RECORDS // 2, "expected": MARKER,
                  "body_tokens_tokenize_endpoint": len(tokens), "source_text_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
        csv_path = directory / "gpu.csv"
        command = ["nvidia-smi", "-i", "0", "--query-gpu=" + ",".join(GPU_FIELDS),
                   "--format=csv,noheader,nounits", "-lms", "500"]
        with csv_path.open("xb") as out:
            monitor = subprocess.Popen(command, stdout=out)
            try:
                report.update(retrieve(engine, prompt))
                if monitor.poll() is not None:
                    raise RuntimeError("The RTX sampler exited during inference.")
            finally:
                if monitor.poll() is None:
                    monitor.terminate()
                monitor.wait(timeout=10)
        report["ended_utc"] = datetime.now(UTC).isoformat()
        report.update(gpu_samples(csv_path))
        (directory / "receipt.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        check_retrieval(report, len(tokens))
        print(f"PASS {backend}: exact marker, {report['usage']['prompt_tokens']} uncached input tokens, "
              f"{report['elapsed_s']:.2f} seconds. {directory}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--backend", choices=TARGETS, required=True)
    cli.add_argument("--evidence", required=True, type=Path)
    args = cli.parse_args()
    path = args.evidence.resolve()
    if not path.is_relative_to(ROOT / "reports") or path.exists():
        cli.error("Choose a fresh directory under reports/.")
    run(args.backend, path)
