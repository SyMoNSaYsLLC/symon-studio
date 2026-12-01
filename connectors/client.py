"""Streamable HTTP MCP client. Credentials are scoped to one immutable connector URL."""
import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
import hmac
import json
import logging
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
if os.name == "nt":
    import win32crypt
else:
    from cryptography.fernet import Fernet

from runtime.config import STUDIO_URL

# SDK diagnostics may include OAuth URLs or server-supplied text. Keep them out of all handlers.
for namespace in ("mcp", "httpx", "httpcore"):
    logger = logging.getLogger(namespace)
    logger.addHandler(logging.NullHandler())
    logger.propagate = False


def endpoint(value):
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or "\\" in value or any(c.isspace() for c in value)):
        raise ValueError("Enter an HTTPS MCP endpoint without credentials, query parameters or fragments.")
    return value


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
    def __init__(self, store):
        self.store = store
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
        cid, url = row["id"], row["url"]
        vault = Vault(self.store, cid)
        callback_uri = f"{STUDIO_URL}/auth/callback/{cid}"

        async def redirect(link):
            if not interactive:
                raise ConnectorError("Sign-in required. Open Connectors and select Discover tools.")
            parts = urlsplit(link)
            if parts.scheme != "https" or not parts.hostname or parts.username:
                raise ConnectorError("Server supplied an invalid sign-in URL.")
            state = parse_qs(parts.query)["state"][0]
            self.signins[cid] = (link, state, asyncio.get_running_loop().create_future())
            self.store.status(cid, "Sign-in required")

        async def callback():
            return await asyncio.wait_for(self.signins[cid][2], 240)

        async def secure_request(req):
            if req.url.scheme != "https":
                raise ConnectorError("The MCP server requested an insecure connection.")

        token = vault.read("bearer")
        auth = None
        if not token:
            metadata = OAuthClientMetadata(client_name="Symon Studio", redirect_uris=[callback_uri],
                                          grant_types=["authorization_code", "refresh_token"],
                                          response_types=["code"], token_endpoint_auth_method="none")
            auth = OAuthClientProvider(url, metadata, vault, redirect, callback)
        headers = {"Authorization": "Bearer " + token} if token else {}
        try:
            async with httpx.AsyncClient(headers=headers, auth=auth, follow_redirects=False,
                                         event_hooks={"request": [secure_request]},
                                         timeout=httpx.Timeout(30, connect=8)) as http:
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

    async def discover(self, cid):
        try:
            async with asyncio.timeout(300), self.session(self.store.get(cid), interactive=True) as session:
                cursor, tools, seen = None, [], set()
                while True:
                    page = await session.list_tools(cursor=cursor)
                    tools.extend({"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema}
                                 for t in page.tools)
                    cursor = page.nextCursor
                    if not cursor:
                        break
                    if cursor in seen or len(tools) > 4096:
                        raise ConnectorError("The MCP tool catalog exceeded the discovery limit.")
                    seen.add(cursor)
            self.store.discovered(cid, tools)
        except Exception as exc:
            self.store.status(cid, explain(exc) or "Discovery failed. Check MCP availability and sign-in settings.")

    async def call(self, cid, name, arguments):
        row = self.store.get(cid)
        if not row or name not in row["enabled"] or row["status"] != "Connected":
            raise ConnectorError("Tool is disabled or disconnected.")
        try:
            async with asyncio.timeout(55), self.session(row) as session:
                # Permissions may change during the network handshake.
                current = self.store.get(cid)
                if name not in current["enabled"] or current["status"] != "Connected":
                    raise ConnectorError("Tool was disabled before dispatch.")
                result = await session.call_tool(name, arguments)
            data = result.structuredContent if result.structuredContent is not None else [
                item.text for item in result.content if item.type == "text"]
            text = json.dumps(data, ensure_ascii=False)
            if len(text) > 5600:
                text = text[:5600] + "… [tool output shortened for the local context]"
            return text, result.isError
        except Exception as exc:
            raise ConnectorError(explain(exc) or "MCP call failed. Check the connector and sign-in.") from None
