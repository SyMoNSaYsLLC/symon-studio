"""Exercise the Windows service entry point and shared Caddy routes on isolated loopback ports."""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


WINDOWS = Path(__file__).resolve().parent
REPO = WINDOWS.parents[2]
APP = REPO / "services" / "connectors" / "kalshi"
HOST = "symoneural.com"
PREFIX = "/mcp/kalshi"
BASE = "https://" + HOST + PREFIX
RESOURCE = "/.well-known/oauth-protected-resource" + PREFIX
AUTHORIZATION = "/.well-known/oauth-authorization-server" + PREFIX
SCOPE = "read::mcp_portfolio"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def check(value, message):
    if not value:
        raise RuntimeError(message)


def request(port, method, path, payload=None):
    # The socket destination is always numeric loopback. Host reproduces the virtual host;
    # discovery documents advertise the canonical HTTPS URI without following it.
    headers = {"Host": HOST, "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2025-11-25"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        conn.request(method, path, body=json.dumps(payload) if payload is not None else None,
                     headers=headers)
        response = conn.getresponse()
        return response.status, dict((k.lower(), v) for k, v in response.getheaders()), response.read()
    finally:
        conn.close()


def free_ports():
    # Hold both until the OS has picked two distinct ephemeral ports.
    with socket.socket() as first, socket.socket() as second:
        for sock in (first, second):
            sock.bind(("127.0.0.1", 0))
        return first.getsockname()[1], second.getsockname()[1]


def sandbox_env(temp, secret_file, bridge_port):
    # The children get no inherited credentials or user Caddy configuration.
    env = {name: os.environ[name] for name in
           ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "PATHEXT", "COMSPEC")
           if name in os.environ}
    for name in ("TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "USERPROFILE",
                 "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        env[name] = str(temp)
    env.update(KALSHI_BRIDGE_PORT=str(bridge_port),
               KALSHI_BRIDGE_SECRET_FILE=str(secret_file),
               PYTHONDONTWRITEBYTECODE="1")
    return env


def wait_ready(bridge_port, proxy_port, bridge, proxy):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        check(bridge.poll() is None and proxy.poll() is None, "A verification child exited at startup")
        try:
            health, _, body = request(bridge_port, "GET", PREFIX + "/healthz")
            if health == 200 and json.loads(body) == {"status": "ok"}:
                if request(proxy_port, "GET", RESOURCE)[0] == 200:
                    return
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(0.1)
    raise RuntimeError("Loopback bridge or proxy did not become ready")


def check_listeners(bridge, proxy, ports):
    # The Windows venv launcher can delegate to a child interpreter.
    script = """
    $ids = @([int]BRIDGE_PID, [int]CADDY_PID)
    $processes = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    do {
        $added = @($processes | Where-Object { $_.ParentProcessId -in $ids -and $_.ProcessId -notin $ids })
        $ids += @($added | ForEach-Object ProcessId)
    } while ($added.Count -gt 0)
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop |
        Where-Object { $_.OwningProcess -in $ids } | Select-Object LocalAddress,LocalPort)
    ConvertTo-Json -Compress -InputObject $listeners
    """.replace("BRIDGE_PID", str(bridge.pid)).replace("CADDY_PID", str(proxy.pid))
    output = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                            check=True, capture_output=True, text=True, timeout=20, creationflags=HIDDEN)
    listeners = {(row["LocalAddress"], row["LocalPort"]) for row in json.loads(output.stdout)}
    check(listeners == {("127.0.0.1", port) for port in ports},
          "Unexpected Windows listening sockets for the two child process trees")


def verify(proxy_port):
    for path, expected in {
        RESOURCE: {"resource": BASE, "authorization_servers": [BASE]},
        AUTHORIZATION: {"issuer": BASE, "authorization_endpoint": BASE + "/authorize",
                        "token_endpoint": BASE + "/token", "registration_endpoint": BASE + "/register",
                        "revocation_endpoint": BASE + "/revoke"},
        PREFIX + "/client.json": {"client_id": BASE + "/client.json",
                                  "redirect_uris": [BASE + "/auth/callback"], "scope": SCOPE},
    }.items():
        status, _, body = request(proxy_port, "GET", path)
        check(status == 200, f"Expected 200 for {path}, got {status}")
        doc = json.loads(body)
        check(all(doc.get(key) == value for key, value in expected.items()),
              f"Unexpected canonical metadata in {path}")
    revoke, _, body = request(proxy_port, "POST", PREFIX + "/revoke")
    check(revoke == 401 and json.loads(body).get("error") == "unauthorized_client",
          "Empty revocation request did not reach the OAuth client-authentication handler")
    methods = {"initialize": {"protocolVersion": "2025-11-25", "capabilities": {},
                              "clientInfo": {"name": "loopback-check", "version": "1"}}}
    for tool in ("get_balance", "get_positions", "get_fills"):
        methods[tool] = {"name": tool, "arguments": {}}
    for name, params in methods.items():
        method = "initialize" if name == "initialize" else "tools/call"
        status, headers, body = request(proxy_port, "POST", PREFIX, {
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        check(status == 401, f"Expected 401 for anonymous {name}, got {status}")
        challenge = headers.get("www-authenticate", "")
        check(challenge.lower().startswith("bearer ") and f'scope="{SCOPE}"' in challenge
              and f'resource_metadata="https://{HOST}{RESOURCE}"' in challenge,
              f"Incomplete OAuth challenge for {name}")
        check(body == b"", f"Expected an empty anonymous challenge body for {name}")
    denied = ("/", "/studio", "/mcp/other", "/mcp/kalshi-old", "/authorize", "/token",
              "/.well-known/oauth-authorization-server", PREFIX + "/unknown", PREFIX + "/healthz")
    for path in denied:
        status = request(proxy_port, "GET", path)[0]
        check(status == 404, f"Expected 404 for {path}, got {status}")
    return {"canonical_metadata_200": [RESOURCE, AUTHORIZATION, PREFIX + "/client.json"],
            "empty_revocation_status": revoke, "portfolio_scope_401": list(methods), "account_data_returned": False, "denied_404": denied}


def stop(process):
    if process is None or process.poll() is not None:
        return
    # Kill only children of the exact process we started, including Windows venv redirectors.
    subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"], creationflags=HIDDEN,
                   capture_output=True, timeout=10)
    process.wait(timeout=5)


def run(caddy):
    check(os.name == "nt", "Run this acceptance check on Windows")
    python = APP / ".venv" / "Scripts" / "python.exe"
    routes = WINDOWS / "routes.caddy"
    for path in (caddy, python, routes):
        check(path.is_file(), f"Missing prerequisite: {path}")
    check(not Path(tempfile.gettempdir()).resolve().is_relative_to(REPO), "TEMP must be outside Git")
    bridge_port, proxy_port = free_ports()
    with tempfile.TemporaryDirectory(prefix="kalshi-loopback-") as temp_name:
        temp = Path(temp_name).resolve()
        # Since Python 3.13 mkdir(mode=0o700) restricts Windows ACLs to user/administrators.
        # On older Python, explicitly restrict the test directory before writing keys.
        if sys.version_info < (3, 13):
            principal = subprocess.check_output(["whoami.exe"], text=True, creationflags=HIDDEN).strip()
            subprocess.run(["icacls.exe", str(temp), "/inheritance:r", "/grant:r", principal + ":(OI)(CI)F"],
                           check=True, capture_output=True, creationflags=HIDDEN)
        secret_file = temp / "oauth.json"
        secret_file.write_text(json.dumps({"jwt_signing_key": secrets.token_urlsafe(48),
            "storage_key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
            "store_path": str(temp / "encrypted-store")}), encoding="utf-8")
        config = temp / "Caddyfile"
        config.write_text("\n".join(["{", "    admin off", "    auto_https off", "    persist_config off", "}",
            f"http://{HOST}:{proxy_port} {{", "    bind 127.0.0.1", f'    import "{routes.as_posix()}"',
            '    handle {', '        respond "Not Found" 404', '    }', '}', '']), encoding="utf-8")
        env = sandbox_env(temp, secret_file, bridge_port)
        caddy_env = {name: value for name, value in env.items() if name != "KALSHI_BRIDGE_SECRET_FILE"}
        subprocess.run([str(caddy), "validate", "--config", str(config), "--adapter", "caddyfile"],
                       check=True, cwd=temp, env=caddy_env, capture_output=True, creationflags=HIDDEN)
        bridge = proxy = None
        try:
            bridge = subprocess.Popen([str(python), "-m", "bridge.windows_service"], cwd=APP, env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=HIDDEN)
            proxy = subprocess.Popen([str(caddy), "run", "--config", str(config), "--adapter", "caddyfile"],
                                     cwd=temp, env=caddy_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=HIDDEN)
            wait_ready(bridge_port, proxy_port, bridge, proxy)
            check_listeners(bridge, proxy, (bridge_port, proxy_port))
            summary = verify(proxy_port)
        finally:
            try:
                stop(proxy)
            finally:
                stop(bridge)
        check(not any(temp.rglob("autosave.json")), "Caddy wrote an autosave file")
        for port in (bridge_port, proxy_port):
            with socket.socket() as probe:
                probe.settimeout(2)
                check(probe.connect_ex(("127.0.0.1", port)) != 0, f"Listener still open on {port}")
    check(not temp.exists(), "Temporary credential directory remains")
    summary.update(bridge_health_direct=200, bridge_port=bridge_port, proxy_port=proxy_port,
                   listening_address="127.0.0.1", ports_released=True, temporary_secrets_removed=True,
                   caddy_autosave_written=False)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caddy", type=Path,
                        default=Path(os.environ.get("ProgramData", r"C:\ProgramData")) /
                        "KalshiBridge" / "bin" / "caddy.exe")
    run(parser.parse_args().caddy.resolve())
