"""Private, OS-authenticated memory probe for the pinned vLLM CUDA worker in WSL."""
import atexit
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import struct
import subprocess
import sys
import threading

PORT = 18191
WHEEL_VERSION = "0.34.0"
BASE_SHA = "fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe"
ADAPTER_SHA = "89f4f81baf9985ac1061bd0e42c23e75328408a44e3ee93e17fcdc296e0b7019"
ADAPTER_CONFIG_SHA = "e3848af8ca7fe6f16e44a152fbae7a4ff192df94743ba128632858a0ab3d5913"
WORKER_CLASS = "runtime.vllm_worker.SymonLabWorker"


def state_dir(create=False):
    path = Path.home() / ".local/state/SymonStudio/vllm-workers"
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = path.stat()
    if path.resolve() != path or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("The worker state directory must be private to the current Linux user.")
    return path


def peer(sock):
    return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))


def publish_worker(stats):
    """Only return the worker's fixed GPU measurements and the client's fresh nonce."""
    path = state_dir(create=True) / f"{os.getpid()}-{secrets.token_hex(5)}.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    path.chmod(0o600)
    server.listen(4)

    def close():
        if server.fileno() >= 0:
            server.shutdown(socket.SHUT_RDWR)
            server.close()
            path.unlink(missing_ok=True)
    atexit.register(close)

    def serve():
        while True:
            try:
                session, _ = server.accept()
            except OSError:
                break
            with session as client:
                client.settimeout(2)
                try:
                    if peer(client)[1] != os.geteuid():
                        continue
                    with client.makefile("rb") as stream:
                        value = stream.readline(40).strip()
                    if re.fullmatch(b"[0-9a-f]{32}", value):
                        payload = {"challenge": value.decode("ascii"), "worker_pid": os.getpid(), **stats()}
                        client.sendall(json.dumps(payload).encode("utf-8") + b"\n")
                except (OSError, ValueError, RuntimeError):
                    continue
    threading.Thread(target=serve, daemon=True, name="Symon vLLM CUDA evidence").start()
    return path, close


def proc_identity(pid):
    directory = Path("/proc") / str(pid)
    status = (directory / "status").read_text()
    if int(re.search(r"^Uid:\s+\d+\s+(\d+)", status, re.M)[1]) != os.geteuid():
        raise ValueError("Expected current Linux user to own the whole vLLM process chain.")
    return (int(re.search(r"^PPid:\s+(\d+)", status, re.M)[1]),
            int((directory / "stat").read_text().rsplit(")", 1)[1].split()[19]),
            (directory / "cgroup").read_text())


def lineage(pid, api_pid):
    _, started, group = proc_identity(api_pid)
    _, worker_started, worker_group = proc_identity(pid)
    if worker_group != group:
        raise ValueError("Worker and model listener are in different Linux cgroups.")
    seen = set()
    while pid != api_pid:
        if pid <= 1 or pid in seen:
            raise ValueError("CUDA process does not descend from the loopback model server.")
        seen.add(pid)
        pid, _, parent_group = proc_identity(pid)
        if parent_group != group:
            raise ValueError("The vLLM process chain changed cgroup.")
    return started, worker_started


def model_listener():
    rows = subprocess.check_output(["/usr/bin/ss", "-Hlnpt", f"sport = :{PORT}"], text=True).splitlines()
    if len(rows) != 1 or rows[0].split()[3] != f"127.0.0.1:{PORT}":
        raise ValueError("Expected exactly one Linux IPv4 loopback model listener.")
    pids = set(re.findall(r"pid=(\d+)", rows[0]))
    if len(pids) != 1:
        raise ValueError("Expected a single identifiable vLLM model listener owner.")
    return int(pids.pop())


def probe(nonce):
    if not re.fullmatch("[a-f0-9]{32}", nonce) or "wsl2" not in os.uname().release.lower() or not os.geteuid():
        raise ValueError("Expected a fresh nonce and the ordinary WSL2 user.")
    api = model_listener()
    process = Path("/proc") / str(api)
    args = (process / "cmdline").read_bytes().decode().split("\0")
    bin_dir = Path.home() / f".local/share/SymonStudio/vllm-{WHEEL_VERSION}/venv/bin"
    if not (process / "exe").samefile(bin_dir / "python") or str(bin_dir / "vllm") not in args[:2]:
        raise ValueError("The model listener did not launch from the lab's pinned vLLM environment.")
    repo = Path(__file__).resolve().parents[1]
    base = repo / "models/incoming/qwen25-05b-7ae5576"
    adapter = repo / "models/adapters/lora/symon-routing-20261203"
    required = (("serve", str(base)), ("--worker-cls", WORKER_CLASS), ("--host", "127.0.0.1"),
                ("--port", str(PORT)), ("--lora-modules", f"symon-lora-lab={adapter}"),
                ("--served-model-name", "symon-qwen-lab"), ("--max-model-len", "512"))
    if any((key, value) not in zip(args, args[1:]) for key, value in required):
        raise ValueError("The serving process did not start with the reviewed base, adapter and worker.")
    workers = []
    for path in state_dir().glob("*.sock"):
        name = re.fullmatch(r"(\d+)-[0-9a-f]{10}", path.stem)
        if not name or not path.is_socket() or path.is_symlink():
            continue
        if path.stat().st_uid != os.geteuid() or stat.S_IMODE(path.stat().st_mode) != 0o600:
            raise ValueError("Expected a private vLLM worker socket.")
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2)
            try:
                client.connect(str(path))
            except (ConnectionRefusedError, FileNotFoundError):
                continue
            pid, uid, _ = peer(client)
            if uid != os.geteuid() or pid != int(name[1]):
                raise ValueError("The worker socket belongs to a different process or user.")
            birth, worker_birth = lineage(pid, api)
            client.sendall(nonce.encode() + b"\n")
            with client.makefile("rb") as stream:
                record = json.loads(stream.readline(4096))
            if (record.get("challenge") != nonce or record.get("worker_pid") != pid
                    or lineage(pid, api) != (birth, worker_birth)):
                raise ValueError("The CUDA worker did not answer this challenge.")
            workers.append(record | {"api_pid": api, "api_start": birth, "worker_start": worker_birth})
    if len(workers) != 1 or model_listener() != api:
        raise ValueError("Could not verify one live vLLM CUDA worker and its listening parent.")
    return workers[0]


if __name__ == "__main__":
    print(json.dumps(probe(sys.argv[1])))
