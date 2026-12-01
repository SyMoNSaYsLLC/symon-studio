"""Serve the first-party release with positive CUDA proof before app ingress opens."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

from .config import ALIAS, HOST, MODEL_PORT, MODEL_SHA
from .gpu import Evidence, GPU, check_model, select_gpu
from .health import ProbeError, has_model, ready, request_json

PROOF_PORT = 8092


def proof():
    return request_json(PROOF_PORT, "/health", timeout=2)


def main():
    binary = "/opt/symon/bin/symoneural-llm"
    model = Path("/models/model.gguf")
    check_model(model, MODEL_SHA)
    info = subprocess.check_output([binary, "--list-devices"], stderr=subprocess.STDOUT, text=True)
    select_gpu(info, "CUDA0", GPU)
    help_text = subprocess.check_output([binary, "--help"], stderr=subprocess.STDOUT, text=True)
    args = [binary, "--model", str(model), "--device", "CUDA0", "--n-gpu-layers", "999",
            "--host", HOST, "--port", str(MODEL_PORT), "--alias", ALIAS, "--parallel", "1",
            "--ctx-size", "4096", "--jinja"]
    for flag in ("--offline", "--no-webui", "--no-agent"):
        if flag in help_text:
            args.append(flag)
    if re.search(r"--fit[ ,]", help_text):
        args.extend(["--fit", "off"])
    if "--log-verbosity" in help_text:
        args.extend(["--log-verbosity", "4"])
    child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace")
    evidence = Evidence("CUDA0", GPU)

    def stop(*_):
        raise SystemExit(0)

    def read_logs():
        for line in child.stdout:
            evidence.observe(line)

    try:
        signal.signal(signal.SIGTERM, stop)
        threading.Thread(target=read_logs, daemon=True).start()
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline and child.poll() is None:
            selected, layers = evidence.snapshot()
            if layers and layers[0] < layers[1]:
                raise RuntimeError("Partial offload refused.")
            if selected and layers and layers[0] == layers[1] > 0 and not evidence.missing_cuda_buffers():
                try:
                    if ready(MODEL_PORT) and has_model(MODEL_PORT, ALIAS):
                        break
                except ProbeError:
                    pass
            time.sleep(.25)
        else:
            raise RuntimeError(f"Custom engine failed GPU readiness: {evidence.snapshot()}, "
                               f"missing buffers {evidence.missing_cuda_buffers()}.")
        result = request_json(MODEL_PORT, "/v1/chat/completions", timeout=90, payload={
            "model": ALIAS, "messages": [{"role":"user","content":"Reply with only the number 42."}],
            "max_tokens": 192, "temperature": 0})
        if result.get("model") != ALIAS or "42" not in (result["choices"][0]["message"]["content"] or ""):
            raise RuntimeError("The custom runtime did not pass the live completion probe.")
        data = {"device": GPU, "layers": list(layers), "context": 4096, "buffers_mib": evidence.cuda_buffers,
                "engine": "symoneural-llm-619b918f", "completion_verified": True, "pid": child.pid}
        print(json.dumps(data), flush=True)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                valid = self.path == "/health" and child.poll() is None
                self.send_response(200 if valid else 503)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data if valid else {}).encode())

        with HTTPServer((HOST, PROOF_PORT), Handler) as http:
            http.timeout = .5
            while child.poll() is None:
                http.handle_request()
        raise RuntimeError("Inference process stopped.")
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    if "--health" in sys.argv:
        sys.exit(0 if proof().get("completion_verified") else 1)
    main()
