"""Run the local Sign in with Symon identity provider on Windows."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from hashlib import file_digest
import json
import os
from pathlib import Path
import platform
import secrets
import socket
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, build_opener, urlopen


ROOT = Path(__file__).resolve().parents[2]
VERSION = "2.19.3"
ASSET = "pocket-id_windows_amd64.exe"
DOWNLOAD = f"https://github.com/pocket-id/pocket-id/releases/download/v{VERSION}/{ASSET}"
ASSET_BYTES = 81_219_584
POCKET_ID_SHA = "714e2d66cd483b2c643784b3a3c2dfee2d26bfdb8fd8bbc75b1d61d4e29a43e1"
POCKET_ID = ROOT / "build" / "symon-identity" / VERSION / ASSET
CADDY_SHA = "2622e239c79df700b0eb92cbd950d1edee365e155a7859f358f0e55f002df591"
CADDYFILE = ROOT / "deploy" / "windows" / "identity" / "Caddyfile"
HOST = "127.0.0.1"
ISSUER = "http://localhost:8792"
HTTP = build_opener(ProxyHandler({}))


def pinned(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest() == expected


def download() -> None:
    if pinned(POCKET_ID, POCKET_ID_SHA):
        print(f"Verified existing Pocket ID v{VERSION} at {POCKET_ID}")
        return
    if POCKET_ID.exists():
        raise RuntimeError(f"Move aside the unverified binary at {POCKET_ID} and retry the download.")
    POCKET_ID.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=POCKET_ID.parent) as staging:
        incoming = Path(staging) / ASSET
        print(f"Downloading the pinned Pocket ID v{VERSION} Windows x64 release…", flush=True)
        with urlopen(DOWNLOAD, timeout=30) as response, incoming.open("xb") as output:
            remaining = ASSET_BYTES
            while chunk := response.read(1024 * 1024):
                remaining -= len(chunk)
                if remaining < 0:
                    raise RuntimeError("Pocket ID download exceeded the published size.")
                output.write(chunk)
        if remaining or not pinned(incoming, POCKET_ID_SHA):
            raise RuntimeError("Pocket ID download failed its published size or SHA-256 check.")
        incoming.rename(POCKET_ID)
    print(f"Verified Pocket ID v{VERSION} at {POCKET_ID}")


def available_ports() -> None:
    for kind, port in ((socket.SOCK_STREAM, 8791), (socket.SOCK_STREAM, 8792), (socket.SOCK_DGRAM, 8793)):
        with socket.socket(socket.AF_INET, kind) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                listener.bind((HOST, port))
            except OSError as exc:
                raise RuntimeError(f"Sign in with Symon cannot bind {HOST}:{port}. Check the current owner.") from exc


def child_environment(state: Path) -> dict[str, str]:
    # Keep other applications' OAuth, database and proxy settings out of the pilot.
    env = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATH",
                                               "PATHEXT", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")
           if name in os.environ}
    key = state / "encryption-key"
    if not key.exists():
        if (state / "data" / "pocket-id.db").exists():
            raise RuntimeError("The database exists but its encryption key is missing. Restore the matching key.")
        with key.open("x", encoding="ascii") as stream:
            stream.write(secrets.token_urlsafe(48))
    env.update(
        APP_URL=ISSUER, HOST=HOST, PORT="8791", ACTORS_HOST=HOST, ACTORS_PORT="8793",
        ENCRYPTION_KEY_FILE=str(key), TRUST_PROXY="false", UI_CONFIG_DISABLED="true",
        APP_NAME="Sign in with Symon", ACCENT_COLOR="#2ee08a", ALLOW_USER_SIGNUPS="disabled",
        ANALYTICS_DISABLED="true", VERSION_CHECK_DISABLED="true", ICON_LIBRARY_URL="disabled",
        LOG_LEVEL="warn", LOG_QUERY_ARGS="false", SYMON_IDENTITY_CADDY_DATA=(state / "caddy").as_posix(),
    )
    return env


def verify_start(children: dict[str, subprocess.Popen]) -> None:
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        for name, child in children.items():
            if child.poll() is not None:
                raise RuntimeError(f"{name} exited during startup ({child.returncode}).")
        try:
            with HTTP.open(ISSUER + "/healthz", timeout=1) as result:
                if result.status != 204:
                    raise RuntimeError("The identity health check failed.")
            with HTTP.open(ISSUER + "/.well-known/openid-configuration", timeout=1) as result:
                discovery = json.load(result)
            if discovery["issuer"] != ISSUER:
                raise RuntimeError("The identity provider advertised an unexpected issuer.")
            return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("The local identity issuer did not become ready within 25 seconds.")


def stop(child: subprocess.Popen) -> None:
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def serve(*, ephemeral: bool, caddy: Path) -> None:
    import win32job

    if not CADDYFILE.is_file():
        raise RuntimeError("Identity Caddyfile is missing.")
    if not pinned(POCKET_ID, POCKET_ID_SHA):
        raise RuntimeError("Pinned Pocket ID binary unavailable. Run the download action first.")
    if not pinned(caddy, CADDY_SHA):
        raise RuntimeError(f"Expected the verified Caddy 2.11.9 Windows x64 binary at {caddy}.")
    available_ports()
    home = Path(os.environ["LOCALAPPDATA"]) / "SymonStudio" / "identity"
    home.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        state = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="test-", dir=home))) if ephemeral else home
        if (state / ".env").exists():
            raise RuntimeError(f"Unexpected .env in the local identity state directory {state}.")
        env = child_environment(state)
        proxy = [str(caddy), "run", "--config", str(CADDYFILE), "--adapter", "caddyfile"]
        job = win32job.CreateJobObject(None, f"SymonIdentity-{secrets.token_hex(16)}")
        stack.callback(job.Close)
        limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
        children = {}
        for name, args in (("Pocket ID", [str(POCKET_ID)]), ("Identity Caddy", proxy)):
            child = subprocess.Popen(args, cwd=state, env=env, stdin=subprocess.DEVNULL,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            children[name] = child
            stack.callback(stop, child)
            win32job.AssignProcessToJobObject(job, int(child._handle))
        verify_start(children)
        print(f"Sign in with Symon is listening at {ISSUER}. Open {ISSUER}/setup for first enrollment.", flush=True)
        print("Ctrl+C stops this identity server and its loopback proxy.", flush=True)
        while all(child.poll() is None for child in children.values()):
            time.sleep(0.25)
        raise RuntimeError("An identity process exited. The launcher stopped the other child.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("download", "serve"))
    parser.add_argument("--ephemeral", action="store_true", help="Use disposable enrollment and state.")
    parser.add_argument("--caddy", type=Path, help="Path to the pinned Caddy executable.", default=Path(
        os.environ.get("ProgramData", r"C:\ProgramData")) / "KalshiBridge" / "bin" / "caddy.exe")
    args = parser.parse_args()
    if os.name != "nt" or platform.machine().lower() != "amd64":
        parser.exit(1, "The pinned local launcher requires Windows x64.\n")
    try:
        if args.action == "download":
            download()
        else:
            serve(ephemeral=args.ephemeral, caddy=args.caddy.resolve())
    except KeyboardInterrupt:
        print("Stopped Sign in with Symon.")
    except (RuntimeError, OSError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
