from contextlib import contextmanager
import socket
import subprocess
import threading
import time
import uuid

import psutil
import win32api
import win32event
import win32job

from .config import ALIAS, BIN, HOST, MODEL_PORT, STUDIO_PORT
from .gpu import Evidence, GPU, LaunchError, child_env, select_gpu
from .health import ProbeError, has_model, ready
from .profiles import get_profile, resolve_artifacts, verified_chat_template


PROFILE_MUTEX = r"Local\SymonStudio-NativeGpuProfile"


@contextmanager
def native_profile_lock():
    """Reserve native GPU mode through startup, serving and shutdown in this Windows session."""
    handle = win32event.CreateMutex(None, False, PROFILE_MUTEX)
    try:
        if win32event.WaitForSingleObject(handle, 0) not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
            raise LaunchError("A Studio GPU profile is already starting or running.")
        try:
            yield
        finally:
            win32event.ReleaseMutex(handle)
    finally:
        win32api.CloseHandle(handle)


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
def serving_model(profile=None):
    if profile is None:
        profile = get_profile()
    if profile.runtime != "llama.cpp":
        raise LaunchError("Choose a verified chat profile for llama.cpp.")
    with native_profile_lock(), _serve_chat(profile) as model:
        yield model


@contextmanager
def _serve_chat(profile):
    check_ports()
    print("Verifying model checksum and CUDA device…", flush=True)
    template = verified_chat_template(profile)
    paths = resolve_artifacts(profile)
    path = paths[0]
    binary = str(BIN / "llama-server.exe")
    env = child_env()
    devices = subprocess.run([binary, "--list-devices"], env=env, capture_output=True,
                             text=True, errors="replace", timeout=30, check=True)
    select_gpu(devices.stdout + devices.stderr, "CUDA0", GPU)
    args = [binary, "--model", str(path), "--device", "CUDA0", "--n-gpu-layers", "999",
            "--fit", "off", "--ctx-size", str(profile.context), "--parallel", "1", "--host", HOST,
            "--port", str(MODEL_PORT), "--alias", profile.id, "--jinja", "--offline",
            "--verbosity", "4", "--no-webui", "--no-agent", "--no-ui-mcp-proxy"]
    if template is not None:
        args.extend(["--chat-template-file", str(template)])
    if profile.accepts_image:
        args.extend(["--mmproj", str(paths[1]), "--mmproj-offload"])
    evidence = Evidence("CUDA0", GPU)
    child = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace",
                             creationflags=subprocess.CREATE_NO_WINDOW)
    job = None
    try:
        job = supervise(child)
        startup_complete = threading.Event()

        def observe():
            for line in child.stdout:
                if not startup_complete.is_set():
                    evidence.observe(line)  # Raw upstream logs can contain request content.

        threading.Thread(target=observe, daemon=True).start()
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise LaunchError(f"llama-server exited during startup ({child.returncode}). Check CUDA and VRAM.")
            selected, layers = evidence.snapshot()
            if layers and layers[0] < layers[1]:
                raise LaunchError(f"Partial offload {layers}. Free GPU memory and relaunch.")
            projector_ready = not profile.accepts_image or evidence.projector_cuda.is_set()
            if selected and layers and layers[0] == layers[1] > 0 and not evidence.missing_cuda_buffers() and projector_ready:
                try:
                    listeners = [c.laddr for c in psutil.Process(child.pid).net_connections(kind="tcp")
                                 if c.status == psutil.CONN_LISTEN]
                    if listeners == [(HOST, MODEL_PORT)] and ready(MODEL_PORT) and has_model(MODEL_PORT, profile.id):
                        break
                except ProbeError:
                    pass
            time.sleep(.25)
        else:
            raise LaunchError(f"GPU verification timed out. Selected={selected}, layers={layers}, "
                              f"missing CUDA buffers={evidence.missing_cuda_buffers()}")
        startup_complete.set()
        proof = {"device": GPU, "layers": list(layers), "context": profile.context,
                 "buffers_mib": dict(evidence.cuda_buffers)}
        if profile.id == ALIAS:
            if evidence.cpu_kv_mib > 0:
                raise LaunchError("The 20B server allocated its KV cache on the host.")
            proof.update(kv_banks_mib=list(evidence.kv_banks_mib), cpu_kv_mib=evidence.cpu_kv_mib)
        if profile.accepts_image:
            proof["projector_device"] = evidence.device
        print(f"{GPU} · {layers[0]}/{layers[1]} GPU layers · {evidence.cuda_buffers} MiB", flush=True)
        yield child, proof
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=10)
        if job:
            win32api.CloseHandle(job)
