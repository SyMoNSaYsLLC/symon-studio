"""Windows CCD active paths, exact mode arrays and a validated two-output transition."""
import base64
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
from pathlib import Path
import time
import os
import uuid

from .config import HOME

user32 = C.WinDLL("user32", use_last_error=True)
U = C.c_uint32
I = C.c_int32
SAVE = HOME / "host" / "display.json"
ACTIVE = 2
USE_SUPPLIED, VALIDATE, APPLY = 0x20, 0x40, 0x80


class Luid(C.Structure):
    _fields_ = [("low", U), ("high", I)]


class Rational(C.Structure):
    _fields_ = [("num", U), ("den", U)]


class Source(C.Structure):
    _fields_ = [("adapter", Luid), ("id", U), ("mode", U), ("status", U)]


class Target(C.Structure):
    _fields_ = [("adapter", Luid), ("id", U), ("mode", U), ("technology", U), ("rotation", U),
                ("scaling", U), ("rate", Rational), ("scan", U), ("available", I), ("status", U)]


class DisplayPath(C.Structure):
    _fields_ = [("source", Source), ("target", Target), ("flags", U)]


class Mode(C.Structure):
    _fields_ = [("type", U), ("id", U), ("adapter", Luid), ("data", C.c_uint64 * 6)]


class SourceMode(C.Structure):
    _fields_ = [("width", U), ("height", U), ("format", U), ("x", I), ("y", I)]


class Header(C.Structure):
    _fields_ = [("type", U), ("size", U), ("adapter", Luid), ("id", U)]


class AdapterName(C.Structure):
    _fields_ = [("header", Header), ("path", C.c_wchar * 128)]


class TargetName(C.Structure):
    _fields_ = [("header", Header), ("flags", U), ("technology", U), ("vendor", C.c_uint16),
                ("product", C.c_uint16), ("instance", U), ("name", C.c_wchar * 64),
                ("path", C.c_wchar * 128)]


if (C.sizeof(DisplayPath), C.sizeof(Mode), C.sizeof(TargetName)) != (72, 64, 420):
    raise RuntimeError("Unsupported Windows display structure layout.")


def check(rc):
    if rc:
        raise OSError(rc, C.FormatError(rc))


def query():
    for attempt in range(5):
        n, m = U(), U()
        check(user32.GetDisplayConfigBufferSizes(ACTIVE, C.byref(n), C.byref(m)))
        paths, modes = (DisplayPath * n.value)(), (Mode * m.value)()
        rc = user32.QueryDisplayConfig(ACTIVE, C.byref(n), paths, C.byref(m), modes, None)
        if rc == 122:
            continue
        check(rc)
        return list(paths[:n.value]), list(modes[:m.value])
    raise RuntimeError("Display topology changed during capture.")


def device(path, cls, kind):
    data = cls()
    data.header = Header(kind, C.sizeof(data), path.adapter, path.id)
    check(user32.DisplayConfigGetDeviceInfo(C.byref(data)))
    return data


def screens(layout):
    paths, modes = layout
    rows = []
    for path in paths:
        target = device(path.target, TargetName, 2)
        adapter = device(path.target, AdapterName, 4).path.upper()
        vendor = "AMD" if "VEN_1002" in adapter else "NVIDIA" if "VEN_10DE" in adapter else "Other"
        if path.source.mode >= len(modes) or modes[path.source.mode].type != 1:
            raise RuntimeError("The active source has no restorable desktop mode.")
        source = SourceMode.from_buffer(modes[path.source.mode].data)
        rows.append({"monitor": target.name, "path": target.path, "vendor": vendor,
                     "output": path.target.technology, "origin": [source.x, source.y],
                     "primary": source.x == source.y == 0, "size": [source.width, source.height],
                     "refresh": [path.target.rate.num, path.target.rate.den],
                     "rotation": path.target.rotation, "scaling": path.target.scaling})
    return rows


def expected_pair(rows):
    if (len(rows) != 2 or sum(r["primary"] for r in rows) != 1
            or sorted(r["vendor"] for r in rows) != ["AMD", "NVIDIA"]
            or not any(r["vendor"] == "AMD" and r["output"] == 10 for r in rows)):
        raise RuntimeError("Expected one extended AMD DisplayPort output and one NVIDIA output.")


def arrays(layout):
    paths, modes = layout
    return (DisplayPath * len(paths))(*paths), (Mode * len(modes))(*modes)


def configure(layout, apply=False):
    paths, modes = arrays(layout)
    for flags in ([VALIDATE, APPLY] if apply else [VALIDATE]):
        check(user32.SetDisplayConfig(len(paths), paths, len(modes), modes, USE_SUPPLIED | flags))


def subset(layout, vendor):
    idx = next(i for i,r in enumerate(screens(layout)) if r["vendor"] == vendor)
    return single_path(layout, idx)


def single_path(layout, idx):
    paths, modes = layout
    path = DisplayPath.from_buffer_copy(paths[idx])
    selected = []
    for part in (path.source, path.target):
        if part.mode >= len(modes):
            raise RuntimeError("Cannot preserve the selected monitor mode.")
        selected.append(Mode.from_buffer_copy(modes[part.mode]))
        part.mode = len(selected) - 1
    source = SourceMode.from_buffer(selected[0].data)
    source.x = source.y = 0
    return [path], selected


def atomic_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    with tmp.open("w", encoding="utf8") as f:
        json.dump(obj, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def save(layout):
    if SAVE.exists():
        raise RuntimeError("A recovery snapshot already exists. Use restore-display first.")
    expected_pair(screens(layout))
    configure(layout)
    paths, modes = (bytes(v) for v in arrays(layout))
    raw = {"paths": base64.b64encode(paths).decode(), "modes": base64.b64encode(modes).decode(),
           "screens": screens(layout)}
    raw["digest"] = hashlib.sha256(paths + modes).hexdigest()
    atomic_json(SAVE, raw)
    load()  # Read back and validate before touching a monitor.


def load():
    raw = json.loads(SAVE.read_text(encoding="utf8"))
    p, m = [base64.b64decode(raw[k], validate=True) for k in ("paths","modes")]
    if hashlib.sha256(p + m).hexdigest() != raw["digest"] or len(p) != 144 or len(m) % 64:
        raise RuntimeError("Invalid display recovery snapshot.")
    layout = list((DisplayPath * 2).from_buffer_copy(p)), list((Mode * (len(m)//64)).from_buffer_copy(m))
    expected_pair(raw["screens"])
    return layout


def matches(rows, wanted):
    return sorted(rows, key=lambda r:r["path"]) == sorted(wanted, key=lambda r:r["path"])


def apply_and_verify(layout):
    wanted = screens(layout)
    configure(layout, apply=True)
    for _ in range(30):
        if matches(screens(query()), wanted):
            return
        time.sleep(.2)
    raise RuntimeError("Windows did not confirm the requested layout, position or refresh rate.")


def restore():
    if not SAVE.exists():
        return
    saved = load()
    original = json.loads(SAVE.read_text(encoding="utf8"))["screens"]
    try:
        if not matches(screens(query()), original):
            if not matches(screens(saved), original):
                raise RuntimeError("Saved monitor identities changed.")
            apply_and_verify(saved)
    except (OSError, RuntimeError):
        # The unplugged target may no longer answer GetDeviceInfo. Select the saved NVIDIA path directly.
        idx = next(i for i, row in enumerate(original) if row["vendor"] == "NVIDIA")
        recovery = single_path(saved, idx)
        if screens(recovery)[0]["path"] != original[idx]["path"]:
            raise RuntimeError("Recovery monitor identity changed. Reconnect the saved monitors.")
        apply_and_verify(recovery)
        raise RuntimeError("NVIDIA output restored. Reconnect AMD and run restore-display again.")
    SAVE.unlink()
