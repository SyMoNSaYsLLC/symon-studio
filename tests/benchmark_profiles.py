"""Benchmark the pinned Windows llama.cpp binary on one verified Studio chat profile."""
import argparse
from datetime import UTC, datetime
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

from runtime.config import BIN, BUILD, ROOT
from runtime.gpu import Evidence, GPU, child_env, select_gpu
from runtime.profiles import get_profile, resolve_artifacts


def summary(rows, microbatches, repetitions):
    """Reject missing or truncated cases before publishing derived measurements."""
    cases = {}
    for row in rows:
        key = row["n_ubatch"], row["n_prompt"], row["n_gen"]
        if (key in cases or len(row["samples_ns"]) != repetitions or min(row["samples_ns"]) <= 0
                or not math.isfinite(row["avg_ts"]) or row["avg_ts"] <= 0):
            raise ValueError(f"Invalid benchmark samples for {key}")
        cases[key] = row
    expected = {(size, p, n) for size in microbatches for p, n in [(2048, 0), (0, 128)]}
    if cases.keys() != expected:
        raise ValueError(f"Incomplete benchmark matrix: {sorted(cases)}")
    return [{"ubatch": b, "prompt_tokens": p, "generated_tokens": n,
             "tokens_per_second": row["avg_ts"], "stddev_tokens_per_second": row["stddev_ts"]}
            for (b, p, n), row in sorted(cases.items())]


def run(profile, directory, microbatches, repetitions):
    from runtime.launch import check_ports, native_profile_lock

    binary = BIN / "llama-bench.exe"
    env = child_env()
    with native_profile_lock():
        check_ports()
        paths = resolve_artifacts(profile)
        artifact = paths[0]
        pins = profile.artifacts
        if profile.branded and artifact.name.lower() == profile.branded.path.lower():
            pins = (profile.branded,)
        devices = subprocess.run([binary, "--list-devices"], env=env, check=True,
                                 capture_output=True, text=True, timeout=30)
        select_gpu(devices.stdout + devices.stderr, "CUDA0", GPU)
        command = [str(binary), "-m", str(artifact), "-dev", "CUDA0", "-ngl", "999", "-b", "2048",
                   "-ub", ",".join(map(str, microbatches)), "-p", "2048", "-n", "128", "-r",
                   str(repetitions), "-o", "json", "-v"]
        started = datetime.now(UTC).isoformat()
        with (directory / "gpu.csv").open("wb") as metrics:
            monitor = subprocess.Popen(["nvidia-smi", "-i", "0",
                "--query-gpu=timestamp,name,driver_version,memory.total,memory.used,utilization.gpu",
                "--format=csv,noheader,nounits", "-lms", "200"], stdout=metrics)
            try:
                with ((directory / "bench.json").open("wb") as stdout,
                      (directory / "bench.log").open("wb") as stderr):
                    subprocess.run(command, env=env, stdout=stdout, stderr=stderr, timeout=600, check=True)
                if monitor.poll() is not None:
                    raise RuntimeError("nvidia-smi stopped during the benchmark")
            finally:
                if monitor.poll() is None:
                    monitor.terminate()
                monitor.wait(timeout=10)
        observed = Evidence("CUDA0", GPU)
        for line in (directory / "bench.log").read_text(errors="replace").splitlines():
            observed.observe(line)
        selected, layers = observed.snapshot()
        if not selected or not layers or not (0 < layers[0] == layers[1]):
            raise RuntimeError("The benchmark did not establish full CUDA offload. Inspect bench.log.")
        samples = [line.split(",") for line in (directory / "gpu.csv").read_text().splitlines()]
        usage = [int(fields[4]) for fields in samples if len(fields) == 6 and fields[1].strip() == GPU
                 and fields[4].strip().isdigit()]
        if not usage:
            raise RuntimeError("No usable RTX memory samples were recorded")
        with binary.open("rb") as src:
            binary_hash = hashlib.file_digest(src, "sha256").hexdigest()
        rows = json.loads((directory / "bench.json").read_bytes())
        report = {"start_utc": started, "end_utc": datetime.now(UTC).isoformat(), "profile": profile.id,
                  "artifacts": [{"file": path.name, "sha256": pin.sha256} for path, pin in zip(paths, pins, strict=True)],
                  "revision": profile.revision, "runtime_build": BUILD, "binary_sha256": binary_hash,
                  "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  "command": command, "device": GPU, "offloaded_layers": layers, "peak_device_mib": max(usage),
                  "measurements": summary(rows, microbatches, repetitions)}
        (directory / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report["measurements"], indent=2))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("profile")
    cli.add_argument("--evidence", required=True, type=Path, help="New directory under reports/")
    cli.add_argument("--ubatch", nargs="+", type=int, choices=(128, 256, 512), default=[512])
    cli.add_argument("--repetitions", type=int, choices=range(3, 11), default=3)
    args = cli.parse_args()
    if sys.platform != "win32":
        cli.error("This benchmark requires the pinned Windows CUDA build.")
    directory = args.evidence.resolve()
    if not directory.is_relative_to((ROOT / "reports").resolve()) or directory.exists():
        cli.error("Choose a new directory under reports/.")
    profile = get_profile(args.profile)
    if profile.runtime != "llama.cpp" or profile.reason or len(set(args.ubatch)) != len(args.ubatch):
        cli.error("Choose an enabled llama.cpp text profile and distinct microbatch sizes.")
    directory.mkdir(parents=True)
    run(profile, directory, args.ubatch, args.repetitions)


if __name__ == "__main__":
    main()
