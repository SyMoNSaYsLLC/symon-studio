"""Windows-only lifecycle controller for the symon-studio-local Compose project."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import uuid

from cryptography.fernet import Fernet
import psutil
import win32api
import win32event

from . import display
from .config import HOME, ROOT, HOST, STUDIO_PORT, model_path
from .download import verify
from .health import request_json

PROJECT = "symon-studio-local"
STATE = HOME / "host"
MODE = STATE / "mode.json"
OWNER = STATE / "owner"
KEY = STATE / "connector.key"
COMPOSE = STATE / "docker-compose-v5.8.1.exe"
COMPOSE_SHA = "7a0e8c884521adfb5dbf7c6250f89172cd7f5cb68ce284c401cc3fe1a116f988"
SERVICES = {"network","model","api","web"}


def run(argv, *, env=None, timeout=45):
    result = subprocess.run(argv, capture_output=True, text=True, errors="replace", env=env, timeout=timeout)
    if result.returncode:
        raise RuntimeError((result.stderr.strip() or result.stdout.strip() or "Command failed")[-1600:])
    return result.stdout.strip()


def state():
    return json.loads(MODE.read_text()) if MODE.exists() else {}


class ControllerBusy(RuntimeError):
    pass


@contextmanager
def lock():
    mutex = win32event.CreateMutex(None, False, "Local\\SymonStudio-Controller")
    try:
        if win32event.WaitForSingleObject(mutex, 0) not in (0, 128):
            raise ControllerBusy("Another Studio mode transition is running.")
        try:
            yield
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        win32api.CloseHandle(mutex)


def prepare():
    STATE.mkdir(parents=True, exist_ok=True)
    if not OWNER.exists():
        with OWNER.open("x") as f:
            f.write(uuid.uuid4().hex)
    if not KEY.exists():
        with KEY.open("xb") as f:
            f.write(Fernet.generate_key())
    if not COMPOSE.exists():
        stage = COMPOSE.with_suffix(".part")
        run(["curl.exe","-q","-fsSL","--proto","=https","--proto-redir","=https","--retry","3","-o",str(stage),
             "https://github.com/docker/compose/releases/download/v5.8.1/docker-compose-windows-x86_64.exe"],
            timeout=300)
        verify(stage, COMPOSE_SHA)
        stage.replace(COMPOSE)
    verify(COMPOSE, COMPOSE_SHA)


def gpu():
    output = run(["nvidia-smi","--query-gpu=name,uuid,memory.used,memory.total","--format=csv,noheader,nounits"])
    rows = [r.split(", ") for r in output.splitlines()]
    matches = [r for r in rows if r[0] == "NVIDIA GeForce RTX 5070 Ti"]
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one RTX 5070 Ti.")
    name, uid, used, total = matches[0]
    return {"name":name,"uuid":uid,"used_mib":int(used),"total_mib":int(total)}


def memory():
    return {"gpu":gpu(), "host_ram_used_mib":round(psutil.virtual_memory().used / 1024**2)}


class Stack:
    def __init__(self):
        cli = shutil.which("docker.exe")
        if not cli:
            raise RuntimeError("Docker Desktop CLI unavailable. Install Docker Desktop with a working WSL 2 backend.")
        self.docker = [cli, "--context", "desktop-linux"]
        context = json.loads(run(self.docker + ["context","inspect","desktop-linux"]))[0]
        endpoint = context["Endpoints"]["docker"]["Host"]
        if not endpoint.lower().startswith("npipe:////./pipe/"):
            raise RuntimeError("Expected a local Docker Desktop named pipe.")
        info = json.loads(run(self.docker + ["info","--format","{{json .}}"]))
        if info["OSType"] != "linux" or "wsl2" not in info["KernelVersion"].lower():
            raise RuntimeError("Studio requires Docker Desktop's local WSL 2 Linux engine.")
        self.env = os.environ.copy()
        for key in list(self.env):
            if key.startswith(("COMPOSE_", "DOCKER_")):
                self.env.pop(key)
        self.env.update(DOCKER_HOST=endpoint, STUDIO_OWNER=OWNER.read_text().strip(),
                        STUDIO_GGUF=str(model_path()), STUDIO_KEY_FILE=str(KEY), STUDIO_GPU_UUID=gpu()["uuid"])
        self.rows()  # Refuse name collisions before any mutation.

    def compose(self, *args, timeout=90):
        return run([str(COMPOSE), "-p", PROJECT, "-f", str(ROOT/"compose.yaml"),
                    "--profile","ingress",*args], env=self.env, timeout=timeout)

    def rows(self):
        ids = run(self.docker + ["ps","-aq","--filter","label=com.docker.compose.project="+PROJECT]).split()
        rows = json.loads(run(self.docker + ["inspect", *ids])) if ids else []
        for row in rows:
            labels = row["Config"]["Labels"]
            if labels.get("com.symonsaysllc.studio") != self.env["STUDIO_OWNER"] or labels.get("com.docker.compose.service") not in SERVICES:
                raise RuntimeError("Project name belongs to a different installation. No container was changed.")
            for ports in (row["HostConfig"].get("PortBindings") or {}).values():
                if any(p["HostIp"] != HOST or p["HostPort"] != str(STUDIO_PORT) for p in ports or []):
                    raise RuntimeError("Unexpected port publication in the Studio project. Inspect the configuration.")
        return rows

    def close_ingress(self):
        self.rows()
        self.compose("stop","web")
        # The namespace may keep its loopback port reserved after nginx stops.
        import http.client
        for _ in range(12):
            conn = http.client.HTTPConnection(HOST, STUDIO_PORT, timeout=1)
            try:
                conn.request("GET", "/health")
                conn.getresponse()
            except (OSError, http.client.HTTPException):
                return
            finally:
                conn.close()
            time.sleep(.25)
        raise RuntimeError("Studio ingress still serves HTTP. Backend stop deferred.")

    def stop(self):
        rows = self.rows()
        if not rows:
            return
        self.close_ingress()
        active = [r for r in rows if r["Config"]["Labels"]["com.docker.compose.service"] == "model"
                  and r["State"]["Running"]]
        before = gpu()["used_mib"]
        released = state().get("gpu_model_mib", 0)
        self.compose("down","--timeout","20",timeout=120)  # Never remove volumes or orphans.
        if self.rows():
            raise RuntimeError("Studio still owns containers after stop.")
        if active and released > 0:
            for _ in range(30):
                if before - gpu()["used_mib"] >= released * .7:
                    return
                time.sleep(.5)
            raise RuntimeError("Studio containers exited; aggregate GPU memory did not confirm release.")
        if active:
            raise RuntimeError("Studio containers exited; no verified allocation baseline was available.")


def server_layout_ok():
    rows = display.screens(display.query())
    return (len(rows) == 1 and rows[0]["vendor"] == "AMD" and rows[0]["output"] == 10 and rows[0]["primary"]
            and rows[0]["path"] == state().get("amd_path"))


def arm_guard(data):
    data.update(session=uuid.uuid4().hex, phase="starting", deadline=time.time()+300,
                parent=os.getpid(), parent_started=psutil.Process().create_time())
    display.atomic_json(MODE, data)
    subprocess.Popen([sys.executable, str(ROOT/"studio.py"), "_guard", data["session"]],
                     creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def guard(session):
    mismatch = 0
    while display.SAVE.exists():
        data = state()
        if data.get("session") != session or data.get("phase") not in {"starting","server"}:
            return
        try:
            good = server_layout_ok()
        except OSError:
            good = False
        mismatch = 0 if good else mismatch + 1
        try:
            owner_alive = psutil.Process(data["parent"]).create_time() == data["parent_started"]
        except psutil.NoSuchProcess:
            owner_alive = False
        expired = data["phase"] == "starting" and (not owner_alive or time.time() > data["deadline"])
        if expired or mismatch >= 4:
            current = state()
            if current.get("session") != session or current.get("phase") not in {"starting","server"}:
                return
            # Restore visibility first if AMD disappears, even when Docker is stalled.
            display.atomic_json(MODE, data | {"phase":"recovery"})
            try:
                display.restore()
            finally:
                try:
                    Stack().stop()
                except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    display.atomic_json(MODE, data | {"phase":"recovery","error":str(exc)})
            return
        time.sleep(1)


def server():
    ensure_compose_display_available()
    previous = state()
    try:
        prepare()
        stack = Stack()
    except (OSError, RuntimeError, subprocess.SubprocessError):
        if display.SAVE.exists():
            display.atomic_json(MODE, previous | {"phase":"recovery"})
            display.restore()
        raise
    if previous.get("phase") == "server" and display.SAVE.exists():
        try:
            healthy = server_layout_ok() and request_json(STUDIO_PORT, "/health").get("gpu", {}).get("completion_verified")
        except (RuntimeError, OSError):
            healthy = False
        if healthy:
            print("Server mode is already active.")
            return
        display.atomic_json(MODE, previous | {"phase":"recovery"})
        try:
            stack.stop()
        finally:
            display.restore()
    if display.SAVE.exists() or stack.rows():
        raise RuntimeError("Incomplete Studio session. Run gaming to close it and recover the original layout.")
    if not model_path().is_file():
        raise RuntimeError("Prepare the verified model before starting the stack.")
    # Image downloads, build failures, Docker problems and port conflicts occur before display mutation.
    from .config import MODEL_SHA
    verify(model_path(), MODEL_SHA)
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((HOST, STUDIO_PORT))
    stack.compose("build","model","api","web",timeout=1800)
    layout = display.query()
    display.expected_pair(display.screens(layout))
    single = display.subset(layout, "AMD")
    display.configure(single)
    data = {"amd_path":display.screens(single)[0]["path"], "before":memory()}
    display.save(layout)
    try:
        arm_guard(data)
        display.apply_and_verify(single)
        stack.compose("up","-d","--wait","--wait-timeout","210","network","model","api",timeout=235)
        proof = json.loads(stack.compose("exec","-T","api","python","-c",
            "import json; from runtime.container_model import proof; print(json.dumps(proof()))"))
        if not proof.get("completion_verified") or not server_layout_ok() or state().get("phase") != "starting":
            raise RuntimeError("Display or CUDA inference proof is missing.")
        data["gpu_model_mib"] = proof["buffers_mib"]["model"]
        display.atomic_json(MODE, data)
        stack.compose("up","-d","--no-deps","web")
        for _ in range(20):
            try:
                if request_json(STUDIO_PORT, "/health").get("gpu",{}).get("completion_verified"):
                    break
            except OSError:
                pass
            except RuntimeError:
                pass
            time.sleep(.4)
        else:
            raise RuntimeError("Studio ingress did not pass the local API probe.")
        if not server_layout_ok() or state().get("phase") != "starting":
            raise RuntimeError("AMD display lost during startup.")
        display.atomic_json(MODE, data | {"phase":"server","after":memory()})
        print("Server mode ready at http://127.0.0.1:8765")
    except BaseException:
        display.atomic_json(MODE, data | {"phase":"recovery"})
        try:
            stack.stop()
        finally:
            display.restore()
        raise


def gaming():
    ensure_compose_display_available()
    data = state()
    if not display.SAVE.exists() and data.get("phase") in (None, "gaming") and not shutil.which("docker.exe"):
        print("No recorded running Studio stack. Docker is unavailable for live inspection.")
        return
    if data:
        display.atomic_json(MODE, data | {"phase":"stopping"})
    try:
        prepare()
        Stack().stop()
    finally:
        display.restore()
    display.atomic_json(MODE, {"phase":"gaming","after":memory()})
    print("Studio ingress closed, containers stopped, original desktop restored.")


def ensure_compose_display_available():
    from . import display_session
    if display_session.RECORD.exists() and display.SAVE.exists():
        raise RuntimeError("A display-only session is active. Run studio.py restore-display first.")


def report():
    from . import display_session
    try:
        stack = Stack()
        docker = [{ "service":r["Config"]["Labels"]["com.docker.compose.service"],
                    "running":r["State"]["Running"]} for r in stack.rows()]
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        docker = str(exc)
    print(json.dumps({"mode":state().get("phase","unmanaged"),"server_display":bool(display_session.read()),
                      "snapshot":display.SAVE.exists(),
                      "displays":display.screens(display.query()),"docker":docker,**memory()},indent=2))
