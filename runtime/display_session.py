"""Guard a Windows display-only session independently of either inference runtime."""
import json
import os
import subprocess
import sys
import time
import uuid

import psutil

from . import display, host
from .config import ROOT

RECORD = host.STATE / "server-display.json"


def read():
    return json.loads(RECORD.read_text(encoding="utf-8")) if RECORD.exists() else {}


def digest():
    return json.loads(display.SAVE.read_text(encoding="utf-8"))["digest"]


def same_snapshot(record):
    return display.SAVE.is_file() and digest() == record.get("snapshot")


def intact(record):
    try:
        return display.matches(display.screens(display.query()), record["wanted"])
    except (OSError, RuntimeError):
        return False


def alive(identity):
    try:
        return psutil.Process(identity["pid"]).create_time() == identity["created"]
    except (KeyError, psutil.NoSuchProcess):
        return False


def arm(record):
    token = uuid.uuid4().hex
    record = record | {"session": token}
    display.atomic_json(RECORD, record)
    ack = host.STATE / (token + ".ready")
    child = subprocess.Popen([sys.executable, str(ROOT / "studio.py"), "_display-guard", token],
                             creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 12
        while child.poll() is None and time.monotonic() < deadline:
            if ack.is_file():
                identity = json.loads(ack.read_text(encoding="utf-8"))
                if not alive(identity):
                    break
                display.atomic_json(RECORD, record | {"guard": identity})
                return
            time.sleep(.1)
        raise RuntimeError("The per-user display watchdog did not start.")
    finally:
        ack.unlink(missing_ok=True)


def restore():
    """Called under the shared controller lock. Preserve the snapshot on incomplete recovery."""
    record = read()
    if record and display.SAVE.exists() and not same_snapshot(record):
        raise RuntimeError("The current recovery snapshot belongs to a different session.")
    previous = host.state()
    if previous and display.SAVE.exists() and not record:
        display.atomic_json(host.MODE, previous | {"phase": "display-restored"})
    display.restore()
    RECORD.unlink(missing_ok=True)


def start():
    """Called under the shared controller lock. Never adopts a Compose or external snapshot."""
    if host.state().get("phase") in {"starting", "server", "stopping", "recovery", "display-restored"}:
        raise RuntimeError("The Compose mode controller owns an active transition or recovery.")
    record = read()
    if display.SAVE.exists():
        if not record or not same_snapshot(record):
            raise RuntimeError("A separate recovery snapshot exists. Complete its session first.")
        display.load()
        if not intact(record):
            restore()
            raise RuntimeError("The guarded display layout changed. Restored the saved desktop.")
        if not alive(record.get("guard", {})):
            try:
                arm(record)
            except BaseException:
                restore()
                raise
        print("The guarded AMD DisplayPort layout is active.")
        return
    if record:
        RECORD.unlink()
    layout = display.query()
    display.expected_pair(display.screens(layout))
    single = display.subset(layout, "AMD")
    display.configure(single)
    display.save(layout)  # Validates and reads back the original mode arrays.
    try:
        arm({"snapshot": digest(), "wanted": display.screens(single)})
        display.apply_and_verify(single)
    except BaseException:
        restore()
        raise
    print("AMD DisplayPort is primary. Run studio.py restore-display to restore the saved desktop.")


def guard(session):
    record = read()
    if not session or record.get("session") != session or not same_snapshot(record):
        return
    identity = {"pid": os.getpid(), "created": psutil.Process().create_time()}
    ack = host.STATE / (session + ".ready")
    display.atomic_json(ack, identity)
    try:
        failures = 0
        while record.get("session") == session and same_snapshot(record):
            failures = 0 if intact(record) else failures + 1
            if failures >= 3:
                try:
                    with host.lock():
                        if read().get("session") == session and same_snapshot(record) and not intact(record):
                            restore()
                            return
                except host.ControllerBusy:
                    pass
            time.sleep(1)
            record = read()
    finally:
        ack.unlink(missing_ok=True)
