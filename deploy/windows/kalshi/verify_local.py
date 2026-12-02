"""Verify Kalshi OAuth, TLS and MCP streaming through isolated Windows loopback processes."""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
from functools import partial
import hashlib
from html.parser import HTMLParser
import http.client
from http.cookies import SimpleCookie
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


WINDOWS = Path(__file__).resolve().parent
REPO = WINDOWS.parents[2]
APP = REPO / "services" / "connectors" / "kalshi"
HOST = "symoneural.com"
PREFIX = "/mcp/kalshi"
BASE = "https://" + HOST + PREFIX
RESOURCE = "/.well-known/oauth-protected-resource" + PREFIX
AUTHORIZATION = "/.well-known/oauth-authorization-server" + PREFIX
SCOPE = "read::mcp_portfolio"
CLIENT_REDIRECT = "https://client.invalid/callback"
PROTOCOL = "2025-11-25"
MAX_RESPONSE_BYTES = 256 * 1024
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def check(value, message):
    if not value:
        raise RuntimeError(message)


class LoopbackHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, port, tls):
        super().__init__(HOST, port, timeout=4, context=tls)
        self.tls = tls

    def connect(self):
        # Connect to loopback without resolving the canonical public hostname, then
        # prove the SNI and certificate name through the client-only fixture CA.
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=self.timeout)
        try:
            self.sock = self.tls.wrap_socket(sock, server_hostname=HOST)
        except BaseException:
            sock.close()
            raise


def read_sse(response, message_id):
    check(response.status == 200 and response.getheader("Content-Type", "").split(";", 1)[0] == "text/event-stream",
          f"MCP message {message_id} did not return a successful event stream")
    remaining = MAX_RESPONSE_BYTES
    data = []
    event = "message"
    while remaining:
        line = response.readline(remaining + 1)
        remaining -= len(line)
        check(bool(line) and remaining >= 0, f"Incomplete MCP event stream for message {message_id}")
        line = line.rstrip(b"\r\n")
        if not line:
            if data:
                message = json.loads(b"\n".join(data))
                if message.get("id") == message_id:
                    check(event == "message" and message.get("jsonrpc") == "2.0" and "result" in message,
                          f"Unexpected MCP event for message {message_id}")
                    return message["result"]
            data.clear()
            event = "message"
        elif line.startswith(b"event:"):
            event = line[6:].strip().decode("ascii")
        elif line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))
    raise RuntimeError(f"MCP event stream exceeded its fixture limit for message {message_id}")


def request(port, method, path, payload=None, *, tls=None, extra_headers=None, form=None, sse_id=None):
    headers = {"Host": HOST, "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": PROTOCOL}
    headers.update(extra_headers or {})
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload)
    elif form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form)
    conn = LoopbackHTTPSConnection(port, tls) if tls else http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        response_headers = {k.lower(): v for k, v in response.getheaders()}
        response_headers["set-cookie"] = response.msg.get_all("Set-Cookie", [])
        body = read_sse(response, sse_id) if sse_id is not None else response.read(MAX_RESPONSE_BYTES + 1)
        if sse_id is None:
            check(len(body) <= MAX_RESPONSE_BYTES, "Unexpected response size in local verification")
        return response.status, response_headers, body
    finally:
        conn.close()


def tls_fixture(temp):
    ca_key = ec.generate_private_key(ec.SECP256R1())
    server_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Kalshi loopback verifier CA")])
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    now = datetime.now(timezone.utc)

    def cert(subject, key):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(ca_name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(hours=1))
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False))

    ca = (cert(ca_name, ca_key).add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), critical=True)
          .sign(ca_key, hashes.SHA256()))
    server = (cert(server_name, server_key).add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
              .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
              .sign(ca_key, hashes.SHA256()))
    ca_path = temp / "ca.pem"
    cert_path = temp / "server.pem"
    key_path = temp / "server.key"
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert_path.write_bytes(server.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(server_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
    return ssl.create_default_context(cafile=str(ca_path)), cert_path, key_path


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


def wait_ready(bridge_port, proxy_port, bridge, proxy, tls):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        check(bridge.poll() is None and proxy.poll() is None, "A verification child exited at startup")
        try:
            health, _, body = request(bridge_port, "GET", PREFIX + "/healthz")
            if health == 200 and json.loads(body) == {"status": "ok"}:
                if request(proxy_port, "GET", RESOURCE, tls=tls)[0] == 200:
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


def rpc(method, params=None, message_id=None):
    message = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    if message_id is not None:
        message["id"] = message_id
    return message


def initialize_params():
    return {"protocolVersion": PROTOCOL, "capabilities": {},
            "clientInfo": {"name": "loopback-check", "version": "1"}}


class ConsentFields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("type") == "hidden" and attrs.get("name"):
            self.hidden[attrs["name"]] = attrs.get("value", "")


def redirect(status, headers, stage):
    check(status == 302 and "location" in headers, f"Expected a fixture OAuth redirect from {stage}, got {status}")
    location = urlsplit(headers["location"])
    return location, parse_qs(location.query)


def browser_cookie(headers):
    cookies = SimpleCookie()
    for value in headers["set-cookie"]:
        cookies.load(value)
    cookie = "; ".join(f"{key}={entry.coded_value}" for key, entry in cookies.items() if entry["max-age"] != "0")
    check(bool(cookie), "Fixture browser response is missing its transaction cookie")
    return {"Cookie": cookie}


def synthetic_grant(call, code):
    status, _, body = call("POST", PREFIX + "/register", {
        "redirect_uris": [CLIENT_REDIRECT], "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "client_name": "Isolated loopback verifier",
    })
    check(status == 201, "Fixture client registration failed")
    client = json.loads(body)["client_id"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    status, headers, _ = call("GET", PREFIX + "/authorize?" + urlencode({
        "client_id": client, "response_type": "code", "redirect_uri": CLIENT_REDIRECT,
        "state": state, "scope": SCOPE, "resource": BASE,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }))
    location, query = redirect(status, headers, "authorize")
    check(location.netloc in ("", HOST) and location.path == PREFIX + "/consent",
          "Unexpected fixture consent route")
    status, headers, body = call("GET", location.path + "?" + urlencode(query, doseq=True))
    check(status == 200, "Fixture consent form did not load")
    form = ConsentFields()
    form.feed(body.decode("utf-8"))
    check({"txn_id", "csrf_token"} <= form.hidden.keys(), "Fixture consent form is missing transaction fields")
    status, headers, _ = call("POST", PREFIX + "/consent", form={**form.hidden, "action": "approve"},
                              extra_headers=browser_cookie(headers))
    upstream, query = redirect(status, headers, "consent")
    check(upstream.scheme == "https" and upstream.hostname == "kalshi.com"
          and query.get("resource") == ["https://api.elections.kalshi.com/mcp"],
          "Fixture consent did not advertise the expected upstream resource")
    # The upstream and downstream redirects are inspected, never followed.
    status, headers, _ = call("GET", PREFIX + "/auth/callback?" + urlencode({
        "code": code, "state": query["state"][0],
    }), extra_headers=browser_cookie(headers))
    downstream, query = redirect(status, headers, "callback")
    check(downstream._replace(query="", fragment="").geturl() == CLIENT_REDIRECT and query.get("state") == [state],
          "Fixture browser state or client redirect changed")
    check(query["code"][0] != code, "Bridge forwarded the provider code to the client")
    status, _, body = call("POST", PREFIX + "/token", form={
        "grant_type": "authorization_code", "client_id": client, "redirect_uri": CLIENT_REDIRECT,
        "code": query["code"][0], "code_verifier": verifier,
    })
    check(status == 200, "Fixture bridge token exchange failed")
    grant = json.loads(body)
    check(grant.get("scope") == SCOPE and grant.get("token_type", "").lower() == "bearer",
          "Fixture grant did not contain the read-only scope")
    return grant["access_token"]


def verify_stream(call, token):
    auth = {"Authorization": "Bearer " + token}
    _, response_headers, initialization = call("POST", PREFIX, rpc("initialize", initialize_params(), 1),
                                               extra_headers=auth, sse_id=1)
    check(initialization.get("protocolVersion") == PROTOCOL and initialization.get("serverInfo"),
          "MCP initialization was not negotiated through Caddy")
    if session_id := response_headers.get("mcp-session-id"):
        auth["Mcp-Session-Id"] = session_id
    status, _, body = call("POST", PREFIX, rpc("notifications/initialized"), extra_headers=auth)
    check(status == 202 and body == b"", "MCP initialized notification was not accepted")
    _, _, tools = call("POST", PREFIX, rpc("tools/list", {}, 2), extra_headers=auth, sse_id=2)
    advertised = tools.get("tools", [])
    names = [tool["name"] for tool in advertised]
    permitted = {"search_markets", "get_market", "get_balance", "get_positions", "get_fills"}
    check(len(names) == len(permitted) and set(names) == permitted and not tools.get("nextCursor"),
          "Unexpected tools on the authorized MCP stream")
    check(all(tool.get("annotations", {}).get("readOnlyHint") is True for tool in advertised),
          "The bridge must advertise its read-only tools")
    _, _, result = call("POST", PREFIX, rpc("tools/call", {"name": "get_balance", "arguments": {}}, 3),
                         extra_headers=auth, sse_id=3)
    check(not result.get("isError"), "Authorized fixture MCP tool failed")
    data = result.get("structuredContent")
    if data is None:
        data = json.loads(result["content"][0]["text"])
    check(data == {"fixture": "read-only"}, "MCP response did not use the disposable authorized grant")
    return {"event_stream_messages_verified": ["initialize", "tools/list", "tools/call"],
            "initialized_status": 202, "synthetic_read_passed": True}


def verify(proxy_port, tls, code):
    call = partial(request, proxy_port, tls=tls)
    for path, expected in {
        RESOURCE: {"resource": BASE, "authorization_servers": [BASE]},
        AUTHORIZATION: {"issuer": BASE, "authorization_endpoint": BASE + "/authorize",
                        "token_endpoint": BASE + "/token", "registration_endpoint": BASE + "/register",
                        "revocation_endpoint": BASE + "/revoke"},
        PREFIX + "/client.json": {"client_id": BASE + "/client.json",
                                  "redirect_uris": [BASE + "/auth/callback"], "scope": SCOPE},
    }.items():
        status, _, body = call("GET", path)
        check(status == 200, f"Expected 200 for {path}, got {status}")
        doc = json.loads(body)
        check(all(doc.get(key) == value for key, value in expected.items()),
              f"Unexpected canonical metadata in {path}")
    revoke, _, body = call("POST", PREFIX + "/revoke")
    check(revoke == 401 and json.loads(body).get("error") == "unauthorized_client",
          "Empty revocation request did not reach the OAuth client-authentication handler")
    methods = {"initialize": initialize_params()}
    for tool in ("get_balance", "get_positions", "get_fills"):
        methods[tool] = {"name": tool, "arguments": {}}
    for name, params in methods.items():
        method = "initialize" if name == "initialize" else "tools/call"
        status, headers, body = call("POST", PREFIX, rpc(method, params, 1))
        check(status == 401, f"Expected 401 for anonymous {name}, got {status}")
        challenge = headers.get("www-authenticate", "")
        check(challenge.lower().startswith("bearer ") and f'scope="{SCOPE}"' in challenge
              and f'resource_metadata="https://{HOST}{RESOURCE}"' in challenge,
              f"Incomplete OAuth challenge for {name}")
        check(body == b"", f"Expected an empty anonymous challenge body for {name}")
    denied = ("/", "/studio", "/mcp/other", "/mcp/kalshi-old", "/authorize", "/token",
              "/.well-known/oauth-authorization-server", PREFIX + "/unknown", PREFIX + "/healthz")
    for path in denied:
        status = call("GET", path)[0]
        check(status == 404, f"Expected 404 for {path}, got {status}")
    origin_status, _, _ = call("POST", PREFIX, rpc("initialize", initialize_params(), 1),
                               extra_headers={"Origin": "https://untrusted.invalid"})
    check(origin_status == 403, "MCP did not reject a foreign Origin")
    report = verify_stream(call, synthetic_grant(call, code))
    return {"canonical_tls_name": HOST, "canonical_metadata_200": [RESOURCE, AUTHORIZATION, PREFIX + "/client.json"],
            "empty_revocation_status": revoke, "portfolio_scope_401": list(methods),
            "anonymous_account_data_returned": False, "denied_404": denied, "foreign_origin_status": origin_status,
            **report}


def stop(process):
    if process is None or process.poll() is not None:
        return
    # Kill only children of the exact process we started, including Windows venv redirectors.
    subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"], creationflags=HIDDEN,
                   capture_output=True, timeout=10)
    process.wait(timeout=5)


def run_fixture_bridge():
    # Only the upstream(s) are replaced. Routing, startup, real downstream token
    # handling, encrypted storage and stream handling are the shipped bridge.
    from loopback_network import install_ipv4_loopback_policy

    install_ipv4_loopback_policy()
    sys.path.insert(0, str(APP))
    from bridge import oauth_server, windows_service
    from fastmcp.server.auth import OAuthProxy

    fixture_code = Path(os.environ["KALSHI_VERIFIER_FIXTURE"]).read_text(encoding="ascii")
    access = secrets.token_urlsafe(48)
    refresh = secrets.token_urlsafe(48)
    redeemed = False

    class Provider:
        client_secret = None

        async def fetch_token(self, *, url, code: str, resource, redirect_uri, code_verifier, **kwargs):
            nonlocal redeemed
            check(url == oauth_server.KALSHI_ISSUER + "/v1/oauth/token"
                  and resource == oauth_server.KALSHI_MCP_URL and redirect_uri == BASE + "/auth/callback"
                  and len(code_verifier) >= 43 and not redeemed and secrets.compare_digest(code, fixture_code),
                  "Unexpected fixture upstream code exchange")
            redeemed = True
            return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "scope": SCOPE,
                    "expires_in": 600, "refresh_expires_in": 3600}

        async def aclose(self):
            pass

    async def upstream(name, args, token):
        if not redeemed or not secrets.compare_digest(token, access):
            raise oauth_server.KalshiAuthError("Fixture account grant required")
        if name != "get_balance" or args != {}:
            raise oauth_server.KalshiUpstreamError("Unexpected fixture tool")
        return {"fixture": "read-only"}

    with (patch.object(OAuthProxy, "_create_upstream_oauth_client", return_value=Provider()),
          patch.object(oauth_server, "create_app", partial(oauth_server.create_app, upstream_call=upstream))):
        windows_service.main()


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
        fixture = temp / "fixture-code"
        code = secrets.token_urlsafe(48)
        fixture.write_text(code, encoding="ascii")
        tls, certificate, private_key = tls_fixture(temp)
        config = temp / "Caddyfile"
        config.write_text("\n".join(["{", "    admin off", "    auto_https off", "    persist_config off",
            "    servers {", "        protocols h1", "    }", "}",
            f"https://{HOST}:{proxy_port} {{", "    bind 127.0.0.1",
            f'    tls "{certificate.as_posix()}" "{private_key.as_posix()}"', f'    import "{routes.as_posix()}"',
            '    handle {', '        respond "Not Found" 404', '    }', '}', '']), encoding="utf-8")
        env = sandbox_env(temp, secret_file, bridge_port)
        caddy_env = {name: value for name, value in env.items() if name != "KALSHI_BRIDGE_SECRET_FILE"}
        env["KALSHI_VERIFIER_FIXTURE"] = str(fixture)
        subprocess.run([str(caddy), "validate", "--config", str(config), "--adapter", "caddyfile"],
                       check=True, cwd=temp, env=caddy_env, capture_output=True, creationflags=HIDDEN)
        bridge = proxy = None
        try:
            bridge = subprocess.Popen([str(python), "-B", str(Path(__file__).resolve()), "--fixture-bridge"], cwd=APP, env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=HIDDEN)
            proxy = subprocess.Popen([str(caddy), "run", "--config", str(config), "--adapter", "caddyfile"],
                                     cwd=temp, env=caddy_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=HIDDEN)
            wait_ready(bridge_port, proxy_port, bridge, proxy, tls)
            check_listeners(bridge, proxy, (bridge_port, proxy_port))
            summary = verify(proxy_port, tls, code)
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
                   caddy_autosave_written=False, tls_trust="fixture CA in verifier client only")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-bridge", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--caddy", type=Path,
                        default=Path(os.environ.get("ProgramData", r"C:\ProgramData")) /
                        "KalshiBridge" / "bin" / "caddy.exe")
    args = parser.parse_args()
    if args.fixture_bridge:
        run_fixture_bridge()
    else:
        run(args.caddy.resolve())
