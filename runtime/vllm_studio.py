"""Attach Studio to an already-running, local Linux CUDA vLLM qualification engine."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

import httpx

from .config import HOST, MODEL_API, MODEL_PORT
from .profiles import Profile

VLLM_VERSION = "0.34.0"
LAB_ALIASES = ("symon-qwen-lab", "symon-lora-lab")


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
                      tool_policy="off", artifacts=())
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


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("alias", choices=LAB_ALIASES)
    args = cli.parse_args()
    if sys.platform != "linux":
        cli.exit(2, "The vLLM CUDA lab requires a Linux host with a visible NVIDIA GPU.\n")
    try:
        attach(args.alias)
    except (ValueError, KeyError, IndexError, OSError, subprocess.SubprocessError, httpx.HTTPError) as err:
        cli.exit(1, f"Studio could not verify the local vLLM engine: {err}\n")
