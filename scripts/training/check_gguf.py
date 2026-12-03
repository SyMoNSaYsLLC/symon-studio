"""Compare a qualified base and adapter on the pinned Windows llama-server, one at a time."""
import argparse
import json
from pathlib import Path
import re
import socket
import subprocess
import threading
import time

import psutil

from runtime.config import BIN, BUILD, HOST
from runtime.gpu import Evidence, GPU, child_env
from runtime.health import ProbeError, has_model
from scripts.training.base import ADAPTER_ALIAS, CONVERTER, sha256
from scripts.training.eval_api import evaluate, retention
from scripts.training.export import verified_adapter
from scripts.training.fit import FIXTURE

PORT = 8094


def run_case(device, base, adapter, dataset):
    with socket.socket() as check:
        check.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        check.bind((HOST, PORT))
    alias = ADAPTER_ALIAS if adapter else "symon-qwen-lab"
    args = [str(BIN / "llama-server.exe"), "--model", str(base), "--alias", alias, "--host", HOST,
            "--port", str(PORT), "--ctx-size", "512", "--parallel", "1", "--threads", "4", "--fit", "off",
            "--jinja", "--offline", "--no-webui", "--no-agent", "--no-ui-mcp-proxy", "--verbosity", "4"]
    env = child_env()
    if device == "cuda":
        args.extend(["--device", "CUDA0", "--n-gpu-layers", "999"])
    else:
        env["CUDA_VISIBLE_DEVICES"] = "-1"
        args.extend(["--device", "none", "--n-gpu-layers", "0", "--no-op-offload"])
    if adapter:
        args.extend(["--lora", str(adapter)])
    evidence = Evidence("CUDA0", GPU)
    adapter_loaded = threading.Event()
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", env=env) as child:
        def observe():
            for line in child.stdout:
                evidence.observe(line)
                if re.search(r"loaded [1-9]\d* tensors from lora file", line):
                    adapter_loaded.set()
        reader = threading.Thread(target=observe, daemon=True)
        reader.start()
        try:
            owner = psutil.Process(child.pid)
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise RuntimeError(f"Owned llama-server exited during startup ({child.returncode}).")
                listeners = [c.laddr for c in owner.net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN]
                if listeners == [(HOST, PORT)]:
                    try:
                        if has_model(PORT, alias):
                            break
                    except ProbeError:
                        pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Timed out waiting for the owned loopback model.")
            selected, layers = evidence.snapshot()
            if adapter and not adapter_loaded.wait(1):
                raise RuntimeError("Missing llama.cpp evidence that LoRA tensors loaded.")
            if device == "cuda" and (not selected or not layers or layers[0] != layers[1]
                                     or layers[0] == 0 or evidence.missing_cuda_buffers()):
                raise RuntimeError("Missing full CUDA offload evidence.")
            return evaluate(PORT, alias, dataset) | {"retention": retention(PORT, alias),
                                                      "gpu_layers": layers, "cuda_buffers_mib": evidence.cuda_buffers,
                                                      "loaded_lora_tensors": adapter_loaded.is_set()}
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=10)
            reader.join(timeout=5)


def main(args):
    training = verified_adapter(args.adapter)
    files = args.adapter / "gguf"
    output = args.receipt or files / f"serving-{args.device}.json"
    if output.exists():
        raise FileExistsError("Choose a fresh --receipt file for a repeat evaluation.")
    metadata = json.loads((files / "conversion.json").read_text(encoding="utf-8"))
    base, adapter = files / "base-f16.gguf", files / "adapter-f16.gguf"
    if (metadata["source"] != CONVERTER or metadata["peft_sha256"] != training["adapter_sha256"]
            or training["dataset_sha256"] != sha256(args.data)
            or sha256(base) != metadata["base_gguf_sha256"] or sha256(adapter) != metadata["adapter_gguf_sha256"]):
        raise ValueError("Conversion files or evaluation data differ from the qualified run.")
    result = {"device": args.device, "runtime": BUILD, "conversion": metadata,
              "baseline": run_case(args.device, base, None, args.data),
              "adapted": run_case(args.device, base, adapter, args.data)}
    result["routing_gate_passed"] = result["adapted"]["exact_match"] > result["baseline"]["exact_match"]
    retention_score = result["adapted"]["retention"]
    result["retention_gate_passed"] = retention_score["exact_match"] == retention_score["examples"]
    with output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    return 0 if result["routing_gate_passed"] else 1


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adapter", type=Path, required=True)
    cli.add_argument("--data", type=Path, default=FIXTURE)
    cli.add_argument("--receipt", type=Path, help="Fresh local receipt path for a repeat run.")
    cli.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    raise SystemExit(main(cli.parse_args()))
