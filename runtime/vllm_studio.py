"""Attach Studio to an already-running, local Linux CUDA vLLM qualification engine."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

import httpx

from .config import HOST, HOME, MODEL_API, MODEL_PORT
from .profiles import Profile
from . import vllm_wsl_probe as worker
from .gpu import GPU

VLLM_VERSION = worker.WHEEL_VERSION
LAB_ALIASES = ("symon-qwen-lab", "symon-lora-lab")
UI_PORT = 18766


def listener_owner(connections):
    rows = [c for c in connections if c.status == "LISTEN" and c.laddr.port == MODEL_PORT]
    if not rows or any(c.laddr.ip != HOST or c.pid is None for c in rows) or len({c.pid for c in rows}) != 1:
        raise ValueError(f"Expected one identifiable loopback vLLM listener at {MODEL_API}.")
    return rows[0].pid


def cuda_allocation(pids, allocations, devices):
    names = dict(row.split(", ", 1) for row in devices.splitlines() if row)
    memory = {}
    for row in allocations.splitlines():
        pid, uuid, used = (field.strip() for field in row.split(","))
        if pid.isdecimal() and int(pid) in pids and used.isdecimal() and int(used) > 0 and uuid in names:
            memory[uuid] = memory.get(uuid, 0) + int(used)
    if len(memory) != 1:
        raise ValueError("Expected a measurable allocation on one NVIDIA GPU owned by the vLLM process tree.")
    uuid, mib = next(iter(memory.items()))
    return {"device": names[uuid], "allocated_mib": mib, "runtime": "vLLM " + VLLM_VERSION}


def check_protocol(http, alias, expected_version=VLLM_VERSION):
    version = http.get("/version").raise_for_status().json().get("version")
    if version != expected_version:
        raise ValueError(f"Expected vLLM {expected_version}; server reported {version!r}.")
    models = http.get("/v1/models").raise_for_status().json()["data"]
    if not any(m.get("id") == alias for m in models):
        raise ValueError(f"vLLM did not advertise {alias}.")
    result = http.post("/v1/chat/completions", json={"model": alias, "max_tokens": 16, "temperature": 0,
                       "messages": [{"role": "user", "content": "Say hello."}]}).raise_for_status().json()
    if result.get("model") != alias or not result["choices"][0]["message"]["content"].strip():
        raise ValueError("vLLM did not complete a request using the selected alias.")


class AttachedProcess:
    def __init__(self, process):
        self.process = process

    def poll(self):
        return None if self.process.is_running() else 1


def serve_attached(process, proof, alias, data):
    from studio_app.api import create_app
    from studio_app.server import serve
    from studio_app.store import Store

    profile = Profile(id=alias, label=f"Symon · {alias} (vLLM lab)", runtime="vllm",
                      tool_policy="off", artifacts=(), context=512)
    print(f"Open http://{HOST}:8765 · {alias} · {proof['device']} · {proof['allocated_mib']} MiB", flush=True)
    serve(create_app(AttachedProcess(process), proof, profile=profile, store=Store(data / "studio.sqlite3")))


def attach(alias):
    import psutil

    process = psutil.Process(listener_owner(psutil.net_connections(kind="tcp")))
    if process.uids().effective != os.geteuid():
        raise ValueError("Run the Studio client and the local vLLM process as the same user.")
    with httpx.Client(base_url=MODEL_API, trust_env=False, timeout=45) as http:
        check_protocol(http, alias)
    pids = {p.pid for p in [process, *process.children(recursive=True)]}

    def query(fields):
        return subprocess.check_output(["nvidia-smi", fields, "--format=csv,noheader,nounits"],
                                       text=True, timeout=10)

    proof = cuda_allocation(pids, query("--query-compute-apps=pid,gpu_uuid,used_gpu_memory"),
                            query("--query-gpu=uuid,name"))
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "SymonStudio"
    serve_attached(process, proof, alias, data)


def confirmed_worker(record, nonce):
    pins = {"challenge": nonce, "runtime_version": VLLM_VERSION, "device": GPU,
            "model_sha256": worker.BASE_SHA, "adapter_sha256": worker.ADAPTER_SHA}
    if (not isinstance(record, dict) or any(record.get(k) != v for k, v in pins.items())
            or any(type(record.get(k)) is not int or record[k] <= 0
                   for k in ("allocated_bytes", "api_pid", "api_start", "worker_pid", "worker_start"))):
        raise ValueError("The Linux CUDA worker did not prove the pinned model, adapter and its own GPU allocation.")
    return {"device": GPU, "allocated_mib": round(record["allocated_bytes"] / 2**20, 2),
            "runtime": "vLLM " + VLLM_VERSION, "os": "linux", "context": 512,
            "model_sha256": worker.BASE_SHA, "adapter_sha256": worker.ADAPTER_SHA,
            "worker_pid": record["worker_pid"], "api_pid": record["api_pid"]}


class WslVllm:
    def __init__(self, distro):
        from .hybrid_studio import distro_output

        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", distro):
            raise ValueError("Invalid WSL2 distribution name.")
        names = distro_output("--list", "--running", "--quiet").splitlines()
        if distro.casefold() not in {s.strip().casefold() for s in names}:
            raise ValueError("Start the selected WSL2 distro and model first.")
        self.distro = distro
        self.script = distro_output("-d", distro, "--exec", "wslpath", "-a", "-u", str(Path(worker.__file__).resolve()))
        self.identity = None

    def check(self):
        from .hybrid_studio import check_relays, distro_output

        check_relays({worker.PORT})
        nonce = secrets.token_hex(16)
        record = json.loads(distro_output("-d", self.distro, "--exec", "python3", "-IB", self.script, nonce))
        proof = confirmed_worker(record, nonce)
        identity = tuple(record[k] for k in ("api_pid", "api_start", "worker_pid", "worker_start"))
        if self.identity is not None and self.identity != identity:
            raise ValueError("The vLLM listener or CUDA worker was replaced. Reattach Studio.")
        self.identity = identity
        return proof

    def poll(self):
        try:
            self.check()
            return None
        except (ValueError, OSError, subprocess.SubprocessError):
            return 1


def attach_wsl(alias, distro, run_dir):
    from .hybrid_studio import run_path, unused
    from studio_app.api import create_app
    from studio_app.server import serve
    from studio_app.store import Store

    unused(UI_PORT)
    run_path(run_dir, HOME / "vllm-runs")
    process = WslVllm(distro)
    process.check()
    url = f"http://{HOST}:{worker.PORT}"
    with httpx.Client(base_url=url, trust_env=False, timeout=60) as http:
        check_protocol(http, alias)
    proof = process.check()
    run_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    profile = Profile(id=alias, label=f"Symon · {alias} (WSL2 vLLM lab)", runtime="vllm",
                      tool_policy="off", artifacts=(), context=512)
    origin = f"http://{HOST}:{UI_PORT}"
    app = create_app(process, proof, profile=profile, store=Store(run_dir / "studio.sqlite3"),
                     studio_url=origin, model_api=url, check_backend=process.check)
    print(f"Open {origin} · {alias} · {GPU} · {proof['allocated_mib']} MiB allocated", flush=True)
    serve(app, port=UI_PORT)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("alias", choices=LAB_ALIASES)
    cli.add_argument("--distro", help="Attach Windows Studio to an attested vLLM worker in this WSL2 distro.")
    cli.add_argument("--run-dir", type=Path, help="Fresh direct child of the local SymonStudio/vllm-runs data folder.")
    args = cli.parse_args()
    if (sys.platform == "win32" and not (args.distro and args.run_dir)
            or sys.platform == "linux" and (args.distro or args.run_dir)
            or sys.platform not in ("linux", "win32")):
        cli.error("Windows attach requires --distro and --run-dir. Linux attach takes the alias only.")
    try:
        if sys.platform == "win32":
            attach_wsl(args.alias, args.distro, args.run_dir)
        else:
            attach(args.alias)
    except (ValueError, KeyError, IndexError, OSError, subprocess.SubprocessError, httpx.HTTPError) as err:
        cli.exit(1, f"Studio could not verify the local vLLM engine: {err}\n")
