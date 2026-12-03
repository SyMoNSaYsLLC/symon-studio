"""Run a separate Windows Studio UI against an authenticated WSL2 CUDA session."""
import argparse
from dataclasses import replace
import hmac
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import socket
import subprocess
import sys

from .config import ALIAS, HOME, HOST
from .gpu import GPU
from .health import ProbeError, request_json
from . import hybrid_engine as engine
from .profiles import Profile, get_profile

UI_PORT = 18765
ORIGIN = f"http://{HOST}:{UI_PORT}"
MODEL_API = f"http://{HOST}:{engine.MODEL_PORT}"
RUNS = HOME / "hybrid-runs"


def run_path(path, root=None):
    root = RUNS if root is None else root
    if not path.is_absolute() or path != path.resolve() or path.parent != root or root != root.resolve():
        raise ValueError(f"Choose a new, direct child directory of {root}.")
    return path


def unused(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind((HOST, port))
        except OSError:
            raise ValueError(f"Local port {port} is occupied. Its owner was left running.") from None


def prepare(path, alias, root=None, *, context=None, ubatch=None):
    run_path(path, root)
    size = engine.profile_context(alias, context)
    opts = {"version": 1}
    if context is not None or ubatch is not None:
        if alias != ALIAS or (ubatch is not None and (type(ubatch) is not int or ubatch not in engine.UBATCH_20B)):
            raise ValueError("Context and microbatch tuning require the 20B profile and an allowed size.")
        opts = {"version": 2, "context": size, "ubatch": ubatch if ubatch is not None else 512}
    for port in (UI_PORT, engine.MODEL_PORT, engine.PROOF_PORT):
        unused(port)
    path.mkdir(parents=True, exist_ok=False)
    with (path / "session.json").open("x", encoding="utf-8") as out:
        json.dump({**opts, "run_id": secrets.token_hex(16), "secret": secrets.token_hex(32),
                   "alias": alias}, out)


def distro_output(*args):
    executable = Path(os.environ["SystemRoot"]) / "System32" / "wsl.exe"
    result = subprocess.run([str(executable), *args], capture_output=True, timeout=12)
    if result.returncode:
        raise ValueError("The requested WSL2 distribution did not complete the identity check.")
    encoding = "utf-16le" if b"\0" in result.stdout else "utf-8-sig"
    return result.stdout.decode(encoding).strip("\ufeff\r\n ")


# Read from inside the selected running distro as well as from Windows. Check both
# see the same challenge and model PID. The shared session secret stays off argv.
WSL_PROBE = """
import json, os, sys, urllib.request
from pathlib import Path
assert "wsl2" in Path("/proc/sys/kernel/osrelease").read_text().lower()
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args): return None
client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
with client.open(sys.argv[1], timeout=3) as reply:
    data = json.loads(reply.read(16385))
assert type(data["pid"]) is int and data["pid"] > 0
assert Path(os.readlink(f'/proc/{data["pid"]}/exe')).name == "symoneural-llm"
print(json.dumps(data))
"""


def check_distro(distro, challenge, proof):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", distro):
        raise ValueError("Invalid WSL distribution name.")
    running = distro_output("--list", "--running", "--quiet").splitlines()
    if distro.casefold() not in {name.strip().casefold() for name in running}:
        raise ValueError("Start the selected WSL2 distribution and its hybrid engine first.")
    path = f"http://{HOST}:{engine.PROOF_PORT}/health?challenge={challenge}"
    observed = json.loads(distro_output("--distribution", distro, "--exec", "python3", "-I", "-c",
                                       WSL_PROBE, path))
    if observed != proof:
        raise ValueError("The selected WSL2 distro and Windows returned different engine identities.")


def relay_path(executable):
    path = Path(executable)
    if path.name.casefold() != "wslrelay.exe" or not path.is_absolute():
        return False
    system = Path(os.environ["SystemRoot"]) / "System32"
    programs = Path(os.environ["ProgramFiles"])
    if path.parent in {system, system / "lxss", programs / "WSL"}:
        return True
    return (path.parent.parent == programs / "WindowsApps" and
            re.fullmatch(r"MicrosoftCorporationII\.WindowsSubsystemForLinux_[\w.]+__8wekyb3d8bbwe",
                         path.parent.name, flags=re.IGNORECASE) is not None)


def check_relays(ports=None):
    import psutil

    ports = {engine.MODEL_PORT, engine.PROOF_PORT} if ports is None else set(ports)
    seen = set()
    try:
        for row in psutil.net_connections(kind="tcp"):
            if row.status != psutil.CONN_LISTEN or row.laddr.port not in ports:
                continue
            if row.laddr.ip not in {HOST, "::1"} or not row.pid or not relay_path(psutil.Process(row.pid).exe()):
                raise ValueError("A hybrid port has a foreign listener or a non-loopback binding.")
            if row.laddr.ip == HOST:
                seen.add(row.laddr.port)
    except psutil.Error:
        raise ValueError("Cannot verify the Windows WSL loopback relay owner.") from None
    if seen != ports:
        raise ValueError("Expected identifiable WSL localhost-forwarding listeners on the requested ports.")


def check_kv_banks(proof):
    banks = proof.get("kv_banks_mib")
    total = (proof.get("buffers_mib") or {}).get("kv")
    if (not isinstance(banks, list) or not banks or type(total) not in (int, float)
            or any(type(n) not in (float, int) or not math.isfinite(n) or n <= 0 for n in banks)
            or not math.isclose(sum(banks), total, abs_tol=.01)
            or type(proof.get("cpu_kv_mib")) not in (float, int) or proof["cpu_kv_mib"] != 0):
        raise ValueError("The Linux engine did not prove that all tuned KV banks reside on CUDA0.")


def verify(proof, session, challenge, upstream):
    alias = session["alias"]
    expected = {"version": session["version"], "os": "linux", "backend": engine.ENGINE, "model_port": engine.MODEL_PORT,
                "runtime_sha256": engine.BINARY_SHA, "alias": alias, "run_id": session["run_id"],
                "challenge": challenge, "device": GPU, **engine.pins(alias, upstream)}
    if (not isinstance(proof, dict) or any(proof.get(k) != v or k not in proof for k, v in expected.items())
            or type(proof["version"]) is not int or proof.get("gpu_ok") is not True
            or proof.get("completion_verified") is not True or type(proof.get("pid")) is not int
            or proof["pid"] <= 0 or type(proof.get("context")) is not int
            or proof["context"] != engine.profile_context(alias, session.get("context"))):
        raise ValueError("The Linux engine did not prove the selected model, GPU and completion.")
    if session["version"] == 2 or "slots" in proof:
        if type(proof.get("slots")) is not int or proof["slots"] != 1:
            raise ValueError("The Linux engine did not attest one active slot.")
    if session["version"] == 2 and (type(proof.get("batch")) is not int or proof["batch"] != engine.BATCH_20B
                                    or type(proof.get("ubatch")) is not int or proof["ubatch"] != session["ubatch"]):
        raise ValueError("The Linux engine did not attest the selected batch and microbatch.")
    signed = proof.get("signature")
    unsigned = {k: v for k, v in proof.items() if k != "signature"}
    if (not isinstance(signed, str) or not re.fullmatch("[a-f0-9]{64}", signed)
            or not hmac.compare_digest(signed, engine.signature(unsigned, session["secret"]))):
        raise ValueError("The Linux engine signature did not match this session.")
    layers, buffers = proof.get("layers"), proof.get("buffers_mib")
    expected_layers = 33 if alias == engine.VISION else 25
    if (not isinstance(layers, list) or len(layers) != 2 or any(type(n) is not int for n in layers)
            or layers != [expected_layers, expected_layers] or not isinstance(buffers, dict)
            or any(type(buffers.get(k)) not in (int, float) or not math.isfinite(buffers[k]) or buffers[k] <= 0
                   for k in ("model", "compute", "kv"))):
        raise ValueError("The Linux engine did not prove full layer, model, KV and compute offload.")
    if session["version"] == 2:
        check_kv_banks(proof)
    if alias == engine.VISION and proof.get("projector_device") != "CUDA0":
        raise ValueError("The Linux vision projector did not prove CUDA offload.")
    if alias in (engine.LORA, engine.BASE) and proof.get("adapter_loaded") is not (alias == engine.LORA):
        raise ValueError("The Linux engine reported an unexpected adapter state.")
    if not isinstance(proof.get("model_path"), str) or not PurePosixPath(proof["model_path"]).is_absolute():
        raise ValueError("The Linux engine did not identify the loaded model file.")
    fields = ("run_id", "device", "layers", "buffers_mib", "context", "slots", "batch", "ubatch", "kv_banks_mib",
              "cpu_kv_mib", "backend", "os", "model_sha256", "model_path",
              "runtime_sha256", "gpu_ok", "completion_verified", "projector_device", "projector_sha256",
              "projector_path", "adapter_sha256", "adapter_loaded", "adapter_path")
    return {"runtime": engine.ENGINE, **{k: proof[k] for k in fields if k in proof}}


class WslEngine:
    def __init__(self, session, upstream):
        self.session, self.upstream = session, upstream
        self.pid = None

    def check(self, distro=None):
        if self.pid is None and distro is None:
            raise ValueError("Verify the running WSL2 distribution before attaching.")
        check_relays()
        challenge = secrets.token_hex(16)
        proof = request_json(engine.PROOF_PORT, f"/health?challenge={challenge}")
        evidence = verify(proof, self.session, challenge, self.upstream)
        if self.pid is not None and self.pid != proof["pid"]:
            raise ValueError("The Linux engine changed process identity. Reattach Studio.")
        if distro is not None:
            check_distro(distro, challenge, proof)
            engine.runtime_capacity(request_json(engine.MODEL_PORT, "/props"), evidence["context"])
        models = request_json(engine.MODEL_PORT, "/v1/models").get("data")
        if (not isinstance(models, list) or len(models) != 1 or not isinstance(models[0], dict)
                or models[0].get("id") != self.session["alias"]):
            raise ValueError("The model listener does not advertise the selected session alias.")
        self.pid = proof["pid"]
        return evidence

    def poll(self):
        try:
            self.check()
        except (ValueError, ProbeError, OSError):
            return 1
        return None


def attach(path, distro, upstream):
    from studio_app.api import create_app
    from studio_app.server import serve
    from studio_app.store import Store

    unused(UI_PORT)
    descriptor = run_path(path) / "session.json"
    if descriptor.resolve() != descriptor:
        raise ValueError("The hybrid session descriptor cannot be a link.")
    session = engine.session_file(descriptor)
    alias = session["alias"]
    engine.pins(alias, upstream)
    process = WslEngine(session, upstream)
    evidence = process.check(distro)
    if alias in (engine.LORA, engine.BASE):
        profile = Profile(id=alias, label=alias + " (WSL2 lab)", runtime="wsl2", tool_policy="off", artifacts=(),
                          context=evidence["context"])
    else:
        profile = replace(get_profile(alias), runtime="wsl2", context=evidence["context"])
    app = create_app(process, evidence, store=Store(path / "studio.sqlite3"), profile=profile,
                     studio_url=ORIGIN, model_api=MODEL_API, check_backend=process.check)
    print(f"Open {ORIGIN} · {alias} · {GPU} · WSL2 {distro}", flush=True)
    serve(app, port=UI_PORT)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    new = commands.add_parser("prepare", help="Create a fresh private session before starting Linux.")
    new.add_argument("--run-dir", type=Path, required=True)
    new.add_argument("--profile", choices=engine.ALIASES, required=True)
    new.add_argument("--context", type=int, help="Opt in to a supported 20B context. The default is 4096 for 20B.")
    new.add_argument("--ubatch", type=int, choices=engine.UBATCH_20B, help="20B microbatch (logical batch 2048).")
    host = commands.add_parser("attach", help="Verify the running WSL2 engine and open a separate UI listener.")
    host.add_argument("--run-dir", type=Path, required=True)
    host.add_argument("--distro", required=True)
    host.add_argument("--upstream", action="store_true", help="Verify the upstream 20B GGUF.")
    args = cli.parse_args()
    if sys.platform != "win32":
        cli.exit(2, "Start the hybrid Studio UI from Windows.\n")
    try:
        if args.action == "prepare":
            prepare(args.run_dir, args.profile, context=args.context, ubatch=args.ubatch)
            print(f"Created {args.run_dir / 'session.json'}. Start the Linux supervisor in WSL2.")
        else:
            attach(args.run_dir, args.distro, args.upstream)
    except (OSError, ValueError, ProbeError, subprocess.SubprocessError) as exc:
        cli.exit(1, f"Hybrid Studio: {exc}\n")


if __name__ == "__main__":
    main()
