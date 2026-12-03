"""Measure sustained, single-slot 20B generation and RTX cooling from the Windows host."""
import argparse
import csv
import ctypes
from datetime import UTC, datetime
from functools import partial
import hashlib
import json
import os
from pathlib import Path
from statistics import mean, median
import subprocess
import threading
import time

import httpx

from runtime.config import ALIAS, ROOT
from runtime.gpu import GPU
from runtime.profiles import get_profile, resolve_artifacts
from tests.benchmark_backends import BODY, qualify, sample
from tests.live_targets import TARGETS
from tests.long_context_retrieval import CONTEXT, check_retrieval, ledger, retrieve


FIELDS = ("name", "memory.used", "utilization.gpu", "temperature.gpu", "temperature.memory", "fan.speed",
          "power.draw.average", "power.draw.instant", "power.limit", "clocks.sm", "clocks.mem",
          "pcie.link.gen.gpucurrent", "pcie.link.width.current", "clocks_event_reasons.hw_thermal_slowdown",
          "clocks_event_reasons.sw_thermal_slowdown", "clocks_event_reasons.sw_power_cap")


class FanRPM:
    """Read real tachometer values using the Windows driver's NVML v1 fan structure."""
    def __init__(self):
        self.nv = ctypes.CDLL(str(Path(os.environ["SystemRoot"]) / "System32/nvml.dll"))
        self.handle = ctypes.c_void_p()
        self.count = ctypes.c_uint()
        if self.nv.nvmlInit_v2():
            raise RuntimeError("Could not initialize NVML.")
        if self.nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.handle)):
            self.close()
            raise RuntimeError("NVML could not select device 0.")
        self.nv.nvmlDeviceGetNumFans(self.handle, ctypes.byref(self.count))

    def read(self):
        readings = []
        for index in range(self.count.value):
            record = (ctypes.c_uint * 3)()
            record[:] = (ctypes.sizeof(record) | 1 << 24, index, 0)
            status = self.nv.nvmlDeviceGetFanSpeedRPM(self.handle, ctypes.byref(record))
            readings.append(record[2] if status == 0 else "N/A")
        return readings

    def close(self):
        self.nv.nvmlShutdown()


class Monitor:
    def __init__(self, directory):
        self.directory = directory
        self.phase = "loaded_idle"
        self.stopped = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self.collect, daemon=True)

    def collect(self):
        try:
            fans = FanRPM()
            try:
                fields = [*FIELDS, *(f"fan_{n}_rpm" for n in range(fans.count.value))]
                smi = str(Path(os.environ["SystemRoot"]) / "System32/nvidia-smi.exe")
                command = [smi, "-i", "0", "--query-gpu=" + ",".join(FIELDS), "--format=csv,noheader,nounits"]
                with (self.directory / "telemetry.csv").open("x", encoding="utf-8", newline="") as out:
                    writer = csv.writer(out)
                    writer.writerow(["utc", "phase", *fields])
                    while not self.stopped.is_set():
                        tick = time.monotonic()
                        phase = self.phase
                        utc = datetime.now(UTC).isoformat(timespec="milliseconds")
                        line = subprocess.check_output(command, text=True, timeout=5).strip()
                        values = next(csv.reader([line], skipinitialspace=True))
                        if len(values) != len(FIELDS) or values[0] != GPU:
                            raise ValueError("Telemetry did not identify the expected GPU and fields.")
                        writer.writerow([utc, phase, *values, *fans.read()])
                        out.flush()
                        self.stopped.wait(max(0, tick + 1 - time.monotonic()))
            finally:
                fans.close()
        except Exception as exc:
            self.error = exc
            self.stopped.set()

    def wait(self, seconds):
        self.stopped.wait(seconds)
        if self.error:
            raise RuntimeError("GPU telemetry stopped") from self.error


def sensors(path):
    with path.open(encoding="utf-8", newline="") as data:
        rows = list(csv.DictReader(data))
    phases = {}
    for phase in dict.fromkeys(r["phase"] for r in rows):
        points = [r for r in rows if r["phase"] == phase]
        summary = {"sample_count": len(points), "first_utc": points[0]["utc"], "last_utc": points[-1]["utc"]}
        for field in points[0]:
            if field.startswith("clocks_event_reasons."):
                summary[field] = {v: sum(r[field] == v for r in points) for v in {r[field] for r in points}}
            elif field not in {"utc", "phase", "name"}:
                numbers = [float(r[field]) for r in points if r[field] not in {"", "N/A", "[N/A]", "[Not Supported]"}]
                summary[field] = ({"min": min(numbers), "mean": round(mean(numbers), 2), "max": max(numbers),
                                   "last": numbers[-1]} if numbers else None)
        phases[phase] = summary
    return phases


def performance(rows):
    return {"requests": len(rows), "completion_tokens": sum(r["usage"]["completion_tokens"] for r in rows),
            "prompt_tokens": sum(r["usage"]["prompt_tokens"] for r in rows),
            "median_prompt_tps": median(r["engine_timings"]["prompt_per_second"] for r in rows),
            "median_engine_decode_tps": median(r["engine_timings"]["predicted_per_second"] for r in rows),
            "median_ttft_ms": median(r["first_token_ms"] for r in rows),
            "median_visible_ms": median(r["first_visible_ms"] for r in rows),
            "median_end_to_end_tps": median(r["end_to_end_tokens_s"] for r in rows)}


def long_request(client, prompt):
    result = retrieve(client, prompt)
    check_retrieval(result)
    return {**result, "first_token_ms": result["first_streamed_token_s"] * 1000,
            "first_visible_ms": result["first_visible_text_s"] * 1000,
            "end_to_end_tokens_s": result["usage"]["completion_tokens"] / result["elapsed_s"]}


def run(backend, seconds, context, directory, workload):
    ui, inference = TARGETS[backend]
    model, = resolve_artifacts(get_profile(ALIAS))
    with (httpx.Client(base_url=ui, trust_env=False, timeout=15) as studio,
          httpx.Client(base_url=inference, trust_env=False, timeout=120) as engine):
        health = studio.get("/health").raise_for_status().json()
        catalog = engine.get("/v1/models").raise_for_status().json()
        props = engine.get("/props").raise_for_status().json()
        proof = qualify(backend, model, health, catalog, props, context=context)
        if workload == "prefill":
            prompt = ledger()
            request = {"workload": "120k middle-record retrieval", "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                       "cache_prompt": False, "context": context}
            measure = partial(long_request, engine, prompt)
        else:
            request = BODY
            measure = partial(sample, engine)
        directory.mkdir(parents=True, exist_ok=False)
        telemetry = Monitor(directory)
        telemetry.thread.start()
        try:
            telemetry.wait(30)
            telemetry.phase = "warmup"
            measure()
            telemetry.phase = "generating"
            start = time.perf_counter()
            rows = []
            with (directory / "requests.jsonl").open("x", encoding="utf-8") as log:
                while time.perf_counter() - start < seconds:
                    telemetry.wait(0)
                    row = measure()
                    row["end_s"] = round(time.perf_counter() - start, 3)
                    log.write(json.dumps(row) + "\n")
                    log.flush()
                    rows.append(row)
            duration = time.perf_counter() - start
            telemetry.phase = "loaded_cooldown"
            telemetry.wait(60)
        finally:
            telemetry.stopped.set()
            telemetry.thread.join(timeout=10)
        if telemetry.error:
            raise RuntimeError("Incomplete GPU telemetry") from telemetry.error
        phases = sensors(directory / "telemetry.csv")
        if phases["generating"]["sample_count"] < seconds * .9:
            raise RuntimeError("Insufficient telemetry coverage for the timed run.")
        window = min(180, duration / 3)
        results = {"backend": backend, "proof": proof, "request": request, "workload": workload,
                   "seconds": duration, "performance": performance(rows),
                   "first_window": performance([r for r in rows if r["end_s"] <= window] or rows[:1]),
                   "last_window": performance([r for r in rows if r["end_s"] > duration - window]),
                   "window_seconds": window, "telemetry": phases, "completed_utc": datetime.now(UTC).isoformat()}
        (directory / "receipt.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(results["performance"], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", required=True, choices=TARGETS)
    parser.add_argument("--seconds", type=int, default=900)
    parser.add_argument("--context", type=int, default=4096, help="Expected context of the already-loaded 20B engine.")
    parser.add_argument("--workload", choices=("decode", "prefill"), default="decode",
                        help="Use repeated short generation or repeated uncached 120k-token retrieval.")
    parser.add_argument("--evidence", required=True, type=Path)
    opts = parser.parse_args()
    path = opts.evidence.resolve()
    if not 60 <= opts.seconds <= 3600 or not path.is_relative_to(ROOT / "reports") or path.exists():
        parser.error("Choose 60–3600 seconds and a fresh path under reports/.")
    if os.name != "nt":
        parser.error("Measure both inference backends from the Windows host.")
    if opts.workload == "prefill" and opts.context != CONTEXT:
        parser.error("The 120k-token workload requires the 131072-token server profile.")
    run(opts.backend, opts.seconds, opts.context, path, opts.workload)
