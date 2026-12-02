from contextlib import contextmanager
import socket
import subprocess
import threading
import time
import uuid

import psutil
import win32api
import win32job

from .config import ALIAS, BIN, HOST, MODEL_PORT, MODEL_SHA, STUDIO_PORT, model_path
from .gpu import Evidence, GPU, LaunchError, check_model, child_env, select_gpu
from .health import ProbeError, has_model, ready


def check_ports():
    for port in (MODEL_PORT, STUDIO_PORT):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((HOST, port))


def supervise(child):
    job = win32job.CreateJobObject(None, "SymonStudio-" + uuid.uuid4().hex)
    limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
    win32job.AssignProcessToJobObject(job, int(child._handle))
    return job


@contextmanager
def serving_model():
    check_ports()
    path = model_path()
    print("Verifying model checksum and CUDA device…", flush=True)
    branded = path.name.lower() == "symon-1.0-20b-mxfp4.gguf"
    expected_sha = "aa019e0fa3ea040280a9013a678d619db6288afaea1f44bfc74a57e690cdb9e9" if branded else MODEL_SHA
    check_model(path, expected_sha)
    binary = str(BIN / "llama-server.exe")
    env = child_env()
    devices = subprocess.run([binary, "--list-devices"], env=env, capture_output=True,
                             text=True, errors="replace", timeout=30, check=True)
    select_gpu(devices.stdout + devices.stderr, "CUDA0", GPU)
    args = [binary, "--model", str(path), "--device", "CUDA0", "--n-gpu-layers", "999",
            "--fit", "off", "--ctx-size", "4096", "--parallel", "1", "--host", HOST,
            "--port", str(MODEL_PORT), "--alias", ALIAS, "--jinja", "--offline",
            "--verbosity", "4", "--no-webui", "--no-agent", "--no-ui-mcp-proxy"]
    evidence = Evidence("CUDA0", GPU)
    child = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace",
                             creationflags=subprocess.CREATE_NO_WINDOW)
    job = None
    try:
        job = supervise(child)

        def observe():
            for line in child.stdout:
                evidence.observe(line)  # Raw upstream logs can contain request content.

        threading.Thread(target=observe, daemon=True).start()
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise LaunchError(f"llama-server exited during startup ({child.returncode}). Check CUDA and VRAM.")
            selected, layers = evidence.snapshot()
            if layers and layers[0] < layers[1]:
                raise LaunchError(f"Partial offload {layers}. Free GPU memory and relaunch.")
            if selected and layers and layers[0] == layers[1] > 0 and not evidence.missing_cuda_buffers():
                try:
                    listeners = [c.laddr for c in psutil.Process(child.pid).net_connections(kind="tcp")
                                 if c.status == psutil.CONN_LISTEN]
                    if listeners == [(HOST, MODEL_PORT)] and ready(MODEL_PORT) and has_model(MODEL_PORT, ALIAS):
                        break
                except ProbeError:
                    pass
            time.sleep(.25)
        else:
            raise LaunchError(f"GPU verification timed out. Selected={selected}, layers={layers}, "
                              f"missing CUDA buffers={evidence.missing_cuda_buffers()}")
        proof = {"device": GPU, "layers": list(layers), "context": 4096,
                 "buffers_mib": dict(evidence.cuda_buffers)}
        print(f"{GPU} · {layers[0]}/{layers[1]} GPU layers · {evidence.cuda_buffers} MiB", flush=True)
        yield child, proof
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=10)
        if job:
            win32api.CloseHandle(job)
