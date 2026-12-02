"""Local acceptance launcher for the reviewed Kalshi OAuth ASGI factory on Windows."""
import argparse
from datetime import datetime, timedelta, timezone
import http.client
import ipaddress
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from key_value.aio.stores.filetree import FileTreeStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
import uvicorn

REPO = Path(__file__).resolve().parents[3]
APP = REPO / "services/connectors/kalshi"
INSPECTOR = Path(r"S:\SymonStudio\tools\mcp-inspector-local\node_modules\@modelcontextprotocol\inspector")
NODE = Path(os.environ["ProgramFiles"]) / "nodejs/node.exe"
HOST, PORT = "127.0.0.1", 8787
PATH = "/mcp/kalshi"
ORIGIN = f"https://{HOST}:{PORT}"
BASE = ORIGIN + PATH
RESOURCE = "/.well-known/oauth-protected-resource" + PATH
ISSUER = "/.well-known/oauth-authorization-server" + PATH
SCOPE = "read::mcp_portfolio"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def local_tls(state):
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    server_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Symon local acceptance CA")])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    def cert(name, key):
        return (x509.CertificateBuilder().subject_name(name).issuer_name(ca_name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(days=1))
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False))
    ca = (cert(ca_name, ca_key).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), True)
          .sign(ca_key, hashes.SHA256()))
    leaf = (cert(leaf_name, server_key).add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(HOST))]), False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(ca_key, hashes.SHA256()))
    for name, certificate in (("ca.pem", ca), ("server.pem", leaf)):
        (state / name).write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (state / "tls.key").write_bytes(server_key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def bridge(state, seen):
    sys.path.insert(0, str(APP))
    from bridge.oauth_server import create_app
    store = FernetEncryptionWrapper(FileTreeStore(data_directory=state / "oauth"),
                                    fernet=Fernet(Fernet.generate_key()))
    app = create_app(jwt_signing_key=secrets.token_urlsafe(48), client_storage=store, base_url=BASE)
    async def observe(scope, receive, send):
        async def response(event):
            if seen is not None and scope["type"] == "http" and event["type"] == "http.response.start":
                # Only endpoint paths and statuses, never headers, query strings, or account data.
                seen.append((scope["method"], scope["path"], event["status"]))
            await send(event)
        return await app(scope, receive, response)
    return uvicorn.Server(uvicorn.Config(observe, host=HOST, port=PORT, workers=1,
        ssl_keyfile=str(state / "tls.key"), ssl_certfile=str(state / "server.pem"),
        access_log=False, log_level="warning", proxy_headers=False))


def check_http(state):
    ctx = ssl.create_default_context(cafile=str(state / "ca.pem"))
    def call(path, method="GET", data=None):
        conn = http.client.HTTPSConnection(HOST, PORT, context=ctx, timeout=5)
        try:
            conn.request(method, path, body=json.dumps(data) if data else None, headers={
                "Accept":"application/json, text/event-stream", "Content-Type":"application/json",
                "MCP-Protocol-Version":"2025-11-25"})
            res = conn.getresponse()
            return res.status, res.getheader("WWW-Authenticate", ""), res.read()
        finally:
            conn.close()
    documents = {}
    for path, expected in {
        PATH+"/healthz":{"status":"ok"},
        RESOURCE:{"resource":BASE, "authorization_servers":[BASE]},
        ISSUER:{"issuer":BASE,"authorization_endpoint":BASE+"/authorize","token_endpoint":BASE+"/token",
                "registration_endpoint":BASE+"/register","revocation_endpoint":BASE+"/revoke"},
        PATH+"/client.json":{"client_id":BASE+"/client.json","redirect_uris":[BASE+"/auth/callback"],
                             "scope":SCOPE}
    }.items():
        status, _, data = call(path)
        require(status == 200, path)
        body = json.loads(data)
        require(all(body.get(k)==v for k,v in expected.items()), path)
        all_urls = []
        values = [body]
        while values:
            value = values.pop()
            if isinstance(value, dict):
                values.extend(value.values())
            elif isinstance(value, list):
                values.extend(value)
            elif isinstance(value, str) and value.startswith(("http://","https://")):
                url = urlsplit(value)
                require(url.scheme=="https" and url.netloc==f"{HOST}:{PORT}", f"Nonlocal metadata URI in {path}")
                all_urls.append(value)
        documents[path]={"status":status,"fields":expected,"all_http_uris":sorted(set(all_urls))}
    unsigned = {}
    for name in ("initialize","get_balance","get_positions","get_fills"):
        init = name == "initialize"
        params = ({"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"local-check","version":"1"}}
                  if init else {"name":name,"arguments":{}})
        status, challenge, data = call(PATH,"POST", {"jsonrpc":"2.0","id":1,
            "method":"initialize" if init else "tools/call","params":params})
        require(status==401 and not data and challenge.lower().startswith("bearer ")
                and f'scope="{SCOPE}"' in challenge and f'resource_metadata="{ORIGIN}{RESOURCE}"' in challenge, name)
        unsigned[name]={"status":status,"body_bytes":len(data),"www_authenticate":challenge}
    return documents, unsigned


def inspector(state, seen):
    pkg=json.loads((INSPECTOR/"package.json").read_text(encoding="utf-8"))
    require(pkg["version"]=="2.17.0","Inspector 2.17.0 is required for this check")
    env = {key:os.environ[key] for key in ("SYSTEMROOT","WINDIR","COMSPEC","SYSTEMDRIVE") if key in os.environ}
    env.update(PATH=str(NODE.parent)+os.pathsep+str(Path(env["SYSTEMROOT"])/"System32"),
               USERPROFILE=str(state), HOME=str(state), APPDATA=str(state), LOCALAPPDATA=str(state),
               TMP=str(state), TEMP=str(state), MCP_STORAGE_DIR=str(state/"inspector"),
               MCP_INSPECTOR_SECRET_STORE="memory", NODE_EXTRA_CA_CERTS=str(state/"ca.pem"),
               NO_PROXY="127.0.0.1,localhost", CI="1")
    argv=[str(NODE),str(INSPECTOR / pkg["bin"]["mcp-inspector"]), "--cli", "--transport","http",
          "--server-url",BASE,"--method","tools/call","--tool-name","get_balance",
          "--stored-auth-only","--connect-timeout","7000","--format","json"]
    start=len(seen)
    run=subprocess.run(argv, cwd=state,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,
                       encoding="utf-8",errors="replace",timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
    diagnostic=(run.stdout+"\n"+run.stderr).lower()
    got401=("POST",PATH,401) in seen[start:]
    require(run.returncode==3 and got401 and "auth_required" in diagnostic,
            f"Inspector did not surface the local OAuth challenge (exit {run.returncode}, HTTP 401 observed={got401})")
    return {"package":pkg["name"],"version":pkg["version"],"argv":argv,"exit":run.returncode,
            "observed_requests":seen[start:],"stdout":run.stdout.strip(),"stderr":run.stderr.strip(),
            "stored_credentials":"empty memory store","interactive_oauth":False}


def check_bind():
    query = (f"@(Get-NetTCPConnection -State Listen -OwningProcess {os.getpid()} -ErrorAction Stop) | "
             "Select-Object LocalAddress,LocalPort,OwningProcess | ConvertTo-Json -Compress")
    run=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",query],
                       capture_output=True,text=True,timeout=20,check=True)
    entry=json.loads(run.stdout)
    require(entry=={"LocalAddress":HOST,"LocalPort":PORT,"OwningProcess":os.getpid()}, "Unexpected listening sockets")
    return entry


def main():
    opt=argparse.ArgumentParser(description=__doc__)
    opt.add_argument("action",choices=("serve","check"))
    opt.add_argument("--receipt",type=Path)
    args=opt.parse_args()
    require(sys.version_info >= (3,13),"Python 3.13+ is required for Windows private-directory ACLs")
    require(Path(sys.executable).resolve()==(APP/".venv/Scripts/python.exe").resolve(),"Use the bridge interpreter")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from loopback_network import install_ipv4_loopback_policy
    install_ipv4_loopback_policy()
    start=datetime.now(timezone.utc).isoformat()
    private_root=Path(os.environ["LOCALAPPDATA"])/"SymonStudio"/"acceptance"
    private_root.mkdir(mode=0o700,parents=True,exist_ok=True)
    with socket.socket() as bound:
        bound.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        bound.bind((HOST,PORT)); bound.listen()
        with tempfile.TemporaryDirectory(prefix="kalshi-",dir=private_root) as tmp:
            state=Path(tmp)
            local_tls(state)
            seen=[] if args.action=="check" else None
            server=bridge(state,seen)
            if args.action=="serve":
                print(f"{BASE}\nPublic CA for this process: {state/'ca.pem'}\nPress Ctrl+C to stop.",flush=True)
                server.run(sockets=[bound])
                return
            worker=threading.Thread(target=server.run,kwargs={"sockets":[bound]},daemon=True)
            worker.start()
            try:
                deadline=time.monotonic()+15
                while not server.started and worker.is_alive() and time.monotonic()<deadline:
                    time.sleep(0.05)
                require(server.started,"Bridge failed to start")
                listener=check_bind()
                documents,unsigned=check_http(state)
                cli=inspector(state,seen)
            finally:
                server.should_exit=True
                worker.join(timeout=10)
                require(not worker.is_alive(),"Acceptance worker did not stop")
    with socket.socket() as probe:
        probe.settimeout(2)
        require(probe.connect_ex((HOST,PORT))!=0,"TCP port remains open")
    require(not state.exists(),"Temporary OAuth and TLS state remains")
    commit=subprocess.check_output(["git","-C",str(REPO),"rev-parse","HEAD"],text=True).strip()
    result={"started_utc":start,"finished_utc":datetime.now(timezone.utc).isoformat(),"commit":commit,
            "factory":"bridge.oauth_server.create_app","local_oauth_base":BASE,"listener":listener,
            "documents":documents,"unsigned":unsigned,"inspector":cli,"port_released":True,
            "per_run_private_state_removed":True,"os_trust_changed":False}
    if args.receipt: args.receipt.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
