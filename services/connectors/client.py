"""Streamable HTTP MCP client. Credentials are scoped to one immutable connector URL."""
import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
import hmac
import json
import logging
import os
import ssl
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.stdio import stdio_client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
if os.name == "nt":
    import win32crypt
else:
    from cryptography.fernet import Fernet

from runtime.config import STUDIO_URL
from .stdio import PREFIX as STDIO_PREFIX, programs

# SDK diagnostics may include OAuth URLs or server-supplied text. Keep them out of all handlers.
for namespace in ("mcp", "httpx", "httpcore"):
    logger = logging.getLogger(namespace)
    logger.addHandler(logging.NullHandler())
    logger.propagate = False


CUDA_LOCAL_MCP = "http://127.0.0.1:8766/mcp"
RAVENCALC_LOCAL_MCP = "http://127.0.0.1:8767/mcp"
BLOCKCHAIN_LOCAL_MCP = "http://127.0.0.1:8768/mcp"
LOCAL_NO_AUTH_MCP = frozenset({CUDA_LOCAL_MCP, RAVENCALC_LOCAL_MCP, BLOCKCHAIN_LOCAL_MCP})
KALSHI_LOCAL_MCP = "https://127.0.0.1:8787/mcp/kalshi"
CUDA_REPORT_TOOL = "get_cuda_qualification_report"
SOURCE_PROVIDERS = frozenset({
    "https://api.githubcopilot.com/mcp/x/repos/readonly",
    "https://drivemcp.googleapis.com/mcp/v1self",
})


def endpoint(value):
    if value.startswith(STDIO_PREFIX):
        if value not in programs():
            raise ValueError("Choose a registered local MCP server.")
        return value
    if value in LOCAL_NO_AUTH_MCP:
        return value
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or "\\" in value or any(c.isspace() for c in value)):
        raise ValueError("Enter an HTTPS MCP endpoint without credentials, query parameters or fragments.")
    return value


def local_kalshi_context():
    """Trust only the launcher CA, only when connecting to the exact local Kalshi URL."""
    base = os.environ.get("LOCALAPPDATA")
    supplied = os.environ.get("SYMON_LOCAL_KALSHI_CA")
    if os.name != "nt" or not base or not supplied:
        raise ConnectorError("Start the local Kalshi bridge and set SYMON_LOCAL_KALSHI_CA to its public CA.")
    try:
        allowed = (Path(base) / "SymonStudio" / "acceptance").resolve(strict=True)
        ca = Path(supplied)
        if not ca.is_absolute() or ca.name != "ca.pem":
            raise ValueError
        ca = ca.resolve(strict=True)
        if ca.parent.parent != allowed or not ca.parent.name.startswith("kalshi-") or not ca.is_file():
            raise ValueError
        return ssl.create_default_context(cafile=str(ca))
    except (OSError, RuntimeError, ValueError):
        raise ConnectorError("The local Kalshi CA must be the active launcher's public ca.pem.") from None


class Vault:
    def __init__(self, store, cid):
        self.store, self.cid = store, cid

    def read(self, kind):
        with self.store.db() as db:
            r = db.execute("SELECT payload FROM credentials WHERE connector=? AND kind=?", (self.cid, kind)).fetchone()
        if r:
            if os.name != "nt":
                cipher = Fernet(Path("/run/secrets/connector_key").read_bytes())
                payload = json.loads(cipher.decrypt(r[0]))
                if payload[:2] != [self.cid, kind]:
                    raise ConnectorError("Credential scope mismatch.")
                return payload[2]
            return win32crypt.CryptUnprotectData(r[0], self.cid.encode(), None, None, 1)[1].decode()
        return None

    def write(self, kind, value):
        if os.name == "nt":
            blob = win32crypt.CryptProtectData(value.encode(), "Symon Studio", self.cid.encode(), None, None, 1)
        else:
            cipher = Fernet(Path("/run/secrets/connector_key").read_bytes())
            blob = cipher.encrypt(json.dumps([self.cid, kind, value]).encode())
        with self.store.db() as db:
            db.execute("INSERT OR REPLACE INTO credentials VALUES(?,?,?)", (self.cid, kind, blob))

    async def get_tokens(self):
        value = self.read("oauth")
        return OAuthToken.model_validate_json(value) if value else None

    async def set_tokens(self, tokens):
        self.write("oauth", tokens.model_dump_json())

    async def get_client_info(self):
        value = self.read("client")
        return OAuthClientInformationFull.model_validate_json(value) if value else None

    async def set_client_info(self, client_info):
        self.write("client", client_info.model_dump_json())


class ConnectorError(RuntimeError):
    pass


def explain(exc):
    if isinstance(exc, BaseExceptionGroup):
        for child in exc.exceptions:
            message = explain(child)
            if message:
                return message
    if isinstance(exc, ConnectorError):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        return f"Server returned HTTP {exc.response.status_code}."
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "The MCP connection timed out."
    if isinstance(exc, httpx.ConnectError):
        return "Could not connect. Check the server address, TLS and network."
    return None


class Connectors:
    def __init__(self, store, *, studio_url=STUDIO_URL):
        self.store = store
        self.studio_url = studio_url
        self.signins = {}
        self.jobs = {}

    def callback(self, cid, code, state):
        pending = self.signins.get(cid)
        if not pending or not hmac.compare_digest(pending[1], state) or pending[2].done():
            return False
        pending[2].set_result((code, state))
        return True

    @asynccontextmanager
    async def session(self, row, *, interactive=False):
        cid, url = row["id"], endpoint(row["url"])
        if url.startswith(STDIO_PREFIX):
            with open(os.devnull, "w") as quiet:
                async with stdio_client(programs()[url], errlog=quiet) as (read, write):
                    async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=45)) as session:
                        await session.initialize()
                        yield session
            return
        local_no_auth = url in LOCAL_NO_AUTH_MCP
        kalshi_local = url == KALSHI_LOCAL_MCP
        vault = Vault(self.store, cid)
        callback_uri = f"{self.studio_url}/auth/callback/{cid}"

        async def redirect(link):
            if not interactive:
                raise ConnectorError("Sign-in required. Open Connectors and select Discover tools.")
            parts = urlsplit(link)
            if (parts.scheme != "https" or not parts.hostname or parts.username
                    or (kalshi_local and parts.netloc != "127.0.0.1:8787")):
                raise ConnectorError("Server supplied an invalid sign-in URL.")
            state = parse_qs(parts.query)["state"][0]
            self.signins[cid] = (link, state, asyncio.get_running_loop().create_future())
            self.store.status(cid, "Sign-in required")

        async def callback():
            return await asyncio.wait_for(self.signins[cid][2], 240)

        async def secure_request(req):
            if local_no_auth:
                if req.url != httpx.URL(url) or "Authorization" in req.headers:
                    raise ConnectorError("Local MCP permits only the pinned endpoint without credentials.")
            elif req.url.scheme != "https":
                raise ConnectorError("The MCP server requested an insecure connection.")
            elif kalshi_local and (req.url.host != "127.0.0.1" or req.url.port != 8787):
                raise ConnectorError("Local Kalshi OAuth must stay on the pinned TLS origin.")

        token = None if local_no_auth else vault.read("bearer")
        auth = None
        transport_opts = {"trust_env": False} if local_no_auth or kalshi_local else {}
        if kalshi_local:
            transport_opts["verify"] = local_kalshi_context()
        if not token and not local_no_auth:
            metadata = OAuthClientMetadata(client_name="Symon Studio", redirect_uris=[callback_uri],
                                          grant_types=["authorization_code", "refresh_token"],
                                          response_types=["code"], token_endpoint_auth_method="none")
            auth = OAuthClientProvider(url, metadata, vault, redirect, callback)
        headers = {"Authorization": "Bearer " + token} if token else {}
        try:
            async with httpx.AsyncClient(headers=headers, auth=auth, follow_redirects=False,
                                         event_hooks={"request": [secure_request]},
                                         timeout=httpx.Timeout(30, connect=8), **transport_opts) as http:
                async with streamable_http_client(url, http_client=http) as (read, write, _):
                    async with ClientSession(read, write, read_timeout_seconds=timedelta(
                            seconds=285 if interactive else 45)) as session:
                        await session.initialize()
                        yield session
        finally:
            if interactive:
                self.signins.pop(cid, None)

    def start(self, cid):
        if cid not in self.jobs or self.jobs[cid].done():
            self.store.status(cid, "Discovering")
            self.jobs[cid] = asyncio.create_task(self.discover(cid))

    @staticmethod
    async def tool_list(session):
        cursor, tools, seen = None, [], set()
        while True:
            page = await session.list_tools(cursor=cursor)
            tools.extend(page.tools)
            if len(tools) > 4096:
                raise ConnectorError("The MCP tool catalog exceeded the discovery limit.")
            cursor = page.nextCursor
            if not cursor:
                return tools
            if cursor in seen:
                raise ConnectorError("The MCP server repeated a discovery page.")
            seen.add(cursor)

    @staticmethod
    def annotated_read(tool):
        hints = tool.annotations
        return bool(hints and hints.readOnlyHint is True and hints.destructiveHint is not True)

    async def discover(self, cid):
        try:
            row = self.store.get(cid)
            async with asyncio.timeout(300), self.session(row, interactive=True) as session:
                tools = [{"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema,
                          "read_only": self.annotated_read(t)} for t in await self.tool_list(session)
                         if row["url"] not in SOURCE_PROVIDERS or self.annotated_read(t)]
            self.store.discovered(cid, tools)
        except Exception as exc:
            self.store.status(cid, explain(exc) or "Discovery failed. Check MCP availability and sign-in settings.")

    async def _call_result(self, cid, name, arguments, *, read_only=False):
        row = self.store.get(cid)
        if not row or name not in row["enabled"] or row["status"] != "Connected":
            raise ConnectorError("Tool is disabled or disconnected.")
        read_only = read_only or row["url"] in SOURCE_PROVIDERS
        try:
            async with asyncio.timeout(55), self.session(row) as session:
                if read_only:
                    matches = [t for t in await self.tool_list(session) if t.name == name]
                    if len(matches) != 1 or not self.annotated_read(matches[0]):
                        raise ConnectorError("The server must declare this tool read-only for this profile.")
                # The user can change permissions during connection or live discovery.
                current = self.store.get(cid)
                if not current or name not in current["enabled"] or current["status"] != "Connected":
                    raise ConnectorError("Tool was disabled before dispatch.")
                if read_only and not any(t["name"] == name and t.get("read_only") is True for t in current["catalog"]):
                    raise ConnectorError("Rediscover the read-only tool before using it with this profile.")
                return await session.call_tool(name, arguments)
        except Exception as exc:
            raise ConnectorError(explain(exc) or "MCP call failed. Check the connector and sign-in.") from None

    @staticmethod
    def result_data(result):
        return result.structuredContent if result.structuredContent is not None else [
            item.text for item in result.content if item.type == "text"]

    async def call(self, cid, name, arguments, *, read_only=False):
        result = await self._call_result(cid, name, arguments, read_only=read_only)
        text = json.dumps(self.result_data(result), ensure_ascii=False)
        if len(text) > 5600:
            text = text[:5600] + "… [tool output shortened for the local context]"
        return text, result.isError

    async def test_cuda(self, cid):
        row = self.store.get(cid)
        if not row or row["url"] != CUDA_LOCAL_MCP:
            raise ConnectorError("This test only runs the local Symon CUDA qualification report.")
        result = await self._call_result(cid, CUDA_REPORT_TOOL, {})
        if result.isError:
            raise ConnectorError("The local CUDA MCP could not read its qualification report.")
        limit = 512 * 1024
        data = result.structuredContent
        if data is None:
            if len(result.content) != 1 or result.content[0].type != "text":
                raise ConnectorError("The local CUDA MCP returned an invalid report.")
            raw = result.content[0].text
            if len(raw) > limit or len(raw.encode("utf-8")) > limit:
                raise ConnectorError("The CUDA qualification report exceeded the display limit.")
            try:
                data = json.loads(raw)
            except (ValueError, RecursionError):
                raise ConnectorError("The local CUDA MCP returned invalid JSON.") from None
        if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
            raise ConnectorError("The local CUDA MCP returned a report without its check list.")
        try:
            size = len(json.dumps(data, ensure_ascii=False, allow_nan=False,
                                  separators=(",", ":")).encode("utf-8"))
        except (ValueError, TypeError, RecursionError):
            raise ConnectorError("The local CUDA MCP returned invalid JSON.") from None
        if size > limit:
            raise ConnectorError("The CUDA qualification report exceeded the display limit.")
        return {"ok": True, "data": data}
