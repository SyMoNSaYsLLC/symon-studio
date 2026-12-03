"""Supervise the pinned first-party Linux ELF for a Windows Studio hybrid session."""
import argparse
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib

from .config import ALIAS, CONTEXT_20B, HOST
from .download import verify
from .gpu import Evidence, GPU, HOST_KV_BUFFER, check_model, child_env, projector_backend, select_gpu
from .health import ProbeError, has_model, ready, request_json
from .profiles import get_profile

ENGINE = "symoneural-llm-619b918f"
BINARY_SHA = "619b918f3f0ac3629c1270320460893627fb8c78d0d4cb22f08e827380d0f35a"
MODEL_PORT, PROOF_PORT = 18091, 18092
VISION, BASE, LORA = "symon-vision-1.0", "symon-qwen-lab", "symon-lora-lab"
ALIASES = (ALIAS, VISION, BASE, LORA)
UBATCH_20B = (128, 256, 512, 1024, 2048)
BATCH_20B = 2048
BATCH_LINE = re.compile(r"\bllama_context: n_(batch|ubatch)\s*=\s*(\d+)\s*$")
LORA_DIR = "adapters/lora/symon-routing-20261203/gguf"
LORA_FILES = [(LORA_DIR + "/base-f16.gguf", "2bc15e7f3b8ab6322786718e351d6a8c85e9a3b55f4baaedbeee9cdf97d13c97"),
              (LORA_DIR + "/adapter-f16.gguf", "4ed47f261e6c80749703b5a625afff8940a8ad941c75a17b24ee43df45bd2fec")]
CUDA_LINE = re.compile(r"using device CUDA0\s*\(|offloaded \d+/\d+ layers? to GPU|"
                       r"CUDA0\s+(model|compute|KV) buffer size\s*=|"
                       r"(?:cudaMalloc failed|CUDA error): out of memory|failed to allocate (?:CUDA0|compute|KV) buffer|"
                       r"loaded \d+ tensors from lora file", re.I)


def artifacts(alias, upstream=False):
    if alias not in ALIASES or (upstream and alias != ALIAS):
        raise ValueError("Invalid hybrid profile or upstream selection.")
    if alias == LORA:
        return LORA_FILES
    if alias == BASE:
        return LORA_FILES[:1]
    profile = get_profile(alias)
    rows = [profile.branded] if alias == ALIAS and not upstream else profile.artifacts
    return [(item.path, item.sha256) for item in rows]


def pins(alias, upstream=False):
    files = artifacts(alias, upstream)
    return {"model_sha256": files[0][1], "projector_sha256": files[1][1] if alias == VISION else None,
            "adapter_sha256": files[1][1] if alias == LORA else None}


def signature(data, secret):
    wire = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hmac.new(bytes.fromhex(secret), wire, hashlib.sha256).hexdigest()


def profile_context(alias, value=None):
    if alias not in ALIASES:
        raise ValueError("Unknown hybrid profile.")
    allowed = CONTEXT_20B if alias == ALIAS else ((4096,) if alias == VISION else (512,))
    if value is None:
        return allowed[0]
    if type(value) is not int or value not in allowed:
        raise ValueError(f"Allowed contexts for {alias}: {', '.join(map(str, allowed))}.")
    return value


def session_file(path):
    if path.stat().st_size > 2048:
        raise ValueError("Invalid session descriptor.")
    data = json.loads(path.read_text(encoding="utf-8"))
    keys = {"alias", "version", "run_id", "secret"}
    if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] not in (1, 2)
            or set(data) != (keys if data["version"] == 1 else keys | {"context", "ubatch"})
            or data["alias"] not in ALIASES
            or not isinstance(data["run_id"], str) or not re.fullmatch(r"[a-f0-9]{32}", data["run_id"])
            or not isinstance(data["secret"], str) or not re.fullmatch(r"[a-f0-9]{64}", data["secret"])):
        raise ValueError("Invalid session descriptor.")
    if data["version"] == 2:
        if (data["alias"] != ALIAS or type(data["context"]) is not int
                or type(data["ubatch"]) is not int or data["ubatch"] not in UBATCH_20B):
            raise ValueError("Tuned sessions require 20B, a numeric context and a supported microbatch.")
        profile_context(data["alias"], data["context"])
    return data


def verify_engine(directory):
    bindir = directory / "bin"
    manifest = json.loads(Path(__file__).with_name("hybrid-elf.json").read_text(encoding="utf-8"))
    if {p.name for p in bindir.iterdir()} != set(manifest["files"]) | set(manifest["links"]):
        raise ValueError("The engine directory must contain the complete, unmodified release bin tree.")
    for name, target in manifest["links"].items():
        path = bindir / name
        if not path.is_symlink() or os.readlink(path) != target:
            raise ValueError(f"Incorrect release library link: {name}")
    for name, digest in manifest["files"].items():
        path = bindir / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Incorrect release file: {name}")
        verify(path, digest)
    binary = bindir / "symoneural-llm"
    with binary.open("rb") as handle:
        if manifest["files"][binary.name] != BINARY_SHA or handle.read(4) != b"\x7fELF":
            raise ValueError("The executable must be the approved Linux ELF.")
    return binary


def verify_models(directory, alias, upstream):
    if directory.resolve(strict=True) != directory:
        raise ValueError("Specify the absolute model directory without symlinks or traversal.")
    paths = []
    for name, digest in artifacts(alias, upstream):
        path = directory / name
        if path.resolve(strict=True) != path or not path.is_relative_to(directory):
            raise ValueError("Linked or escaping artifact path.")
        check_model(path, digest)
        paths.append(path)
    return paths


def arguments(help_text, binary, alias, files, *, context=None, ubatch=None):
    context = profile_context(alias, context)
    flags = ["--model", str(files[0]), "--alias", alias, "--host", HOST, "--port", str(MODEL_PORT),
             "--device", "CUDA0", "--n-gpu-layers", "999", "--ctx-size", str(context), "--parallel", "1",
             "--fit", "off", "--jinja", "--offline", "--no-agent", "--no-webui", "--verbosity", "4"]
    if alias in (VISION, LORA):
        flags.extend(["--mmproj" if alias == VISION else "--lora", str(files[1])])
    if ubatch is not None:
        if alias != ALIAS or type(ubatch) is not int or ubatch not in UBATCH_20B:
            raise ValueError("Only tuned 20B sessions accept a microbatch setting.")
        flags.extend(["--batch-size", str(BATCH_20B), "--ubatch-size", str(ubatch)])
    supported = set(re.findall(r"(?<![\w-])--[a-z0-9][a-z0-9-]*", help_text))
    missing = [f for f in flags if f.startswith("--") and f not in supported]
    if missing:
        raise ValueError("The first-party runtime lacks required CLI options: " + " ".join(missing))
    return [str(binary), *flags], context


def owned_listener(pid):
    """Check the owned Linux process's actual listening sockets through procfs."""
    proc = Path("/proc") / str(pid)
    try:
        return listener_at(proc)
    except OSError:
        return False


def listener_at(proc):
    inodes = set()
    for entry in (proc / "fd").iterdir():
        try:
            target = os.readlink(entry)
        except FileNotFoundError:
            continue
        if match := re.fullmatch(r"socket:\[(\d+)\]", target):
            inodes.add(match[1])
    listeners = []
    for family in ("tcp", "tcp6"):
        table = proc / "net" / family
        if table.exists():
            for row in table.read_text().splitlines()[1:]:
                fields = row.split()
                if fields[3] == "0A" and fields[9] in inodes:
                    listeners.append(fields[1])
    return listeners == [f"0100007F:{MODEL_PORT:04X}"]


def image_data(red, green, blue):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    side = 216
    scanline = b"\x00" + bytes([red, green, blue]) * side
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", side, side, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(scanline * side)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def probe_completion(alias):
    if alias == VISION:
        cases = []
        for name, rgb in [("blue", (0, 0, 255)), ("red", (255, 0, 0))]:
            content = [{"type": "text", "text": "What is the main color of this image? Answer with the color name."},
                       {"type": "image_url", "image_url": {"url": image_data(*rgb)}}]
            cases.append(([{"role": "user", "content": content}], name))
    elif alias == LORA:
        cases = [([{"role": "system", "content": "Classify a request using the Symon lab routing convention. Reply with the single routing color."},
                   {"role": "user", "content": "Draw an old stone lighthouse."}], "amber")]
    elif alias == BASE:
        cases = [([{"role": "user", "content": "What is 2 plus 2? Reply with only the digit."}], "4")]
    else:
        cases = [([{"role": "user", "content": "What is 7 times 8? Reply with only the number."}], "56")]
    for messages, expected in cases:
        result = request_json(MODEL_PORT, "/v1/chat/completions", timeout=100, payload={
            "model": alias, "messages": messages, "temperature": 0, "max_tokens": 256})
        choice = result["choices"][0]
        content = (choice["message"].get("content") or "").strip().lower()
        if alias == VISION:
            colors = set(re.findall(r"\b(?:red|blue|green|yellow|purple|orange|black|white)\b", content))
            correct = colors == {expected}
        else:
            correct = content == expected
        if result.get("model") != alias or choice.get("finish_reason") != "stop" or not correct:
            raise RuntimeError("The selected engine failed its profile-specific completion control.")


def check_loopback_ports(ports):
    for port in ports:
        with socket.socket() as check:
            # Allow the previous server's TIME_WAIT sockets, while refusing a current listener.
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            check.bind((HOST, port))
            check.listen(1)


def runtime_capacity(props, context):
    settings = props.get("default_generation_settings")
    actual = settings.get("n_ctx") if isinstance(settings, dict) else None
    slots = props.get("total_slots")
    if type(actual) is not int or actual != context or type(slots) is not int or slots != 1:
        raise ValueError(f"The running engine must report a {context}-token context and one slot.")
    return {"context": actual, "slots": slots}


def run(args):
    kernel = Path("/proc/sys/kernel/osrelease").read_text().lower()
    if "microsoft" not in kernel or "wsl2" not in kernel:
        raise RuntimeError("This hybrid supervisor requires a verified WSL 2 Linux kernel.")
    session = session_file(args.session_file)
    alias = session["alias"]
    engine_root = args.engine_dir.resolve(strict=True)
    binary = verify_engine(engine_root)
    files = verify_models(args.models, alias, args.upstream)
    check_loopback_ports((MODEL_PORT, PROOF_PORT))
    env = {k: v for k, v in child_env().items() if not k.startswith("LD_")}
    cuda = engine_root / "cuda/usr/local/cuda-13.0/targets/x86_64-linux/lib"
    env["LD_LIBRARY_PATH"] = f"{binary.parent}:{cuda}:/usr/lib/wsl/lib"

    def inspect(flag):
        return subprocess.check_output([str(binary), flag], env=env, stderr=subprocess.STDOUT,
                                       text=True, errors="replace", timeout=30)
    select_gpu(inspect("--list-devices"), "CUDA0", GPU)
    argv, context = arguments(inspect("--help"), binary, alias, files, context=session.get("context"),
                              ubatch=session.get("ubatch"))
    directory = Path.home() / ".local/state/SymonStudio/hybrid" / session["run_id"]
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    logfile = directory / "engine.cuda.log"
    fd = os.open(logfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as capture:
        print(f"Linux startup CUDA evidence: {logfile}", flush=True)
        serve_engine(session, args.upstream, files, argv, context, env, capture)


def serve_engine(session, upstream, files, argv, context, env, capture):
    alias = session["alias"]
    gpu = Evidence("CUDA0", GPU)
    lora_loaded = threading.Event()
    ready_for_requests = threading.Event()
    capture_failed = threading.Event()
    batches = {}
    child = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace")
    def observe():
        for line in child.stdout:
            if ready_for_requests.is_set():
                continue
            batch = BATCH_LINE.search(line)
            if batch:
                batches[batch[1]] = int(batch[2])
            if len(line) <= 1024 and (batch or CUDA_LINE.search(line) or HOST_KV_BUFFER.search(line)
                                      or projector_backend(line) == "CUDA0"):
                try:
                    capture.write(line)
                    capture.flush()
                except OSError:
                    capture_failed.set()
                    return
            gpu.observe(line)
            if re.search(r"loaded [1-9]\d* tensors from lora file", line):
                lora_loaded.set()
    reader = threading.Thread(target=observe, daemon=True)
    try:
        reader.start()
        deadline = time.monotonic() + 180
        while child.poll() is None and time.monotonic() < deadline:
            if capture_failed.is_set():
                raise RuntimeError("Unable to persist the CUDA startup evidence.")
            selected, layers = gpu.snapshot()
            if layers and layers[0] < layers[1]:
                raise RuntimeError("Partial offload refused.")
            if (selected and layers and layers[0] == layers[1] > 0 and not gpu.missing_cuda_buffers()
                    and (alias != VISION or gpu.projector_cuda.is_set())
                    and (alias != LORA or lora_loaded.is_set()) and owned_listener(child.pid)):
                try:
                    if ready(MODEL_PORT) and has_model(MODEL_PORT, alias):
                        break
                except ProbeError:
                    pass
            time.sleep(.25)
        else:
            raise RuntimeError(f"First-party engine failed readiness: layers={gpu.snapshot()[1]}, "
                               f"missing CUDA buffers={gpu.missing_cuda_buffers()}, exit={child.poll()}.")
        ready_for_requests.set()
        capacity = runtime_capacity(request_json(MODEL_PORT, "/props"), context)
        if session["version"] == 2:
            if gpu.cpu_kv_mib > 0 or not gpu.kv_banks_mib:
                raise ValueError("Tuned 20B requires all KV allocations on CUDA0.")
            if batches != {"batch": BATCH_20B, "ubatch": session["ubatch"]}:
                raise ValueError(f"Running 20B batch settings differ from the requested settings: {batches}")
            capacity.update(batches, kv_banks_mib=list(gpu.kv_banks_mib), cpu_kv_mib=gpu.cpu_kv_mib)
        probe_completion(alias)
        proof = {"version": session["version"], "run_id": session["run_id"], "alias": alias, "model_port": MODEL_PORT,
                 "backend": ENGINE, "os": "linux", "runtime_sha256": BINARY_SHA, **pins(alias, upstream),
                 "pid": child.pid, "device": GPU, "layers": list(layers), "buffers_mib": dict(gpu.cuda_buffers),
                 "model_path": str(files[0]), **capacity, "gpu_ok": True, "completion_verified": True}
        if alias == VISION:
            proof.update(projector_device="CUDA0", projector_path=str(files[1]))
        if alias in (BASE, LORA):
            proof.update(adapter_loaded=alias == LORA, adapter_path=str(files[1]) if alias == LORA else None)
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                status, body = 404, {}
                healthy = child.poll() is None and owned_listener(child.pid)
                if self.headers.get("Host") != f"{HOST}:{PROOF_PORT}":
                    status = 403
                elif self.path == "/health":
                    status, body = (200, {"status": "ready"}) if healthy else (503, {})
                elif match := re.fullmatch(r"/health\?challenge=([a-f0-9]{32})", self.path):
                    status = 200 if healthy else 503
                    if healthy:
                        body = proof | {"challenge": match[1]}
                        body["signature"] = signature(body, session["secret"])
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        with ThreadingHTTPServer((HOST, PROOF_PORT), Handler) as server:
            server.timeout = .5
            print(f"Ready: {alias}, RTX CUDA {layers[0]}/{layers[1]}, proof on {HOST}:{PROOF_PORT}", flush=True)
            while child.poll() is None:
                server.handle_request()
        raise RuntimeError("The inference process exited.")
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if reader.is_alive():
            reader.join(timeout=5)
        child.stdout.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-file", type=Path, required=True)
    parser.add_argument("--engine-dir", type=Path, required=True, help="Verified release root containing bin and cuda.")
    parser.add_argument("--models", type=Path, required=True, help="Absolute root of the existing model files.")
    parser.add_argument("--upstream", action="store_true", help="Use the pinned upstream 20B instead of branded 20B.")
    params = parser.parse_args()
    if sys.platform != "linux":
        parser.exit(2, "Run the first-party ELF supervisor inside Linux.\n")
    def stop(*_):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, stop)
    try:
        run(params)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, str(error) + "\n")
