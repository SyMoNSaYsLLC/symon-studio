"""Read-only Kalshi tools and the per-user OAuth boundary for remote MCP."""

from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from typing import Annotated, Any, Awaitable, Callable, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.fernet import Fernet
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import OAuthProxy
from fastmcp.server.dependencies import get_access_token
from key_value.aio._utils.sanitization import PassthroughStrategy
from key_value.aio.stores.filetree import FileTreeStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.responses import JSONResponse, Response

from .oauth_security import KalshiGrantVerifier, KalshiOAuthProxy, public_client_revocation
from .oauth_trace import OAuthTrace

PUBLIC_BASE_URL = "https://symoneural.com/mcp/kalshi"
KALSHI_MCP_URL = "https://api.elections.kalshi.com/mcp"
KALSHI_ISSUER = "https://api.elections.kalshi.com"
PORTFOLIO_SCOPE = "read::mcp_portfolio"
PUBLIC_TOOLS = frozenset({"search_markets", "get_market"})
PORTFOLIO_TOOLS = frozenset({"get_balance", "get_positions", "get_fills"})
MAX_UPSTREAM_BYTES = 2 * 1024 * 1024
UPSTREAM_TIMEOUT_SECONDS = 10
Ticker = Annotated[str, Field(pattern=r"^[A-Z0-9_-]{1,128}$")]
Limit = Annotated[int, Field(strict=True, ge=1, le=10)]
UpstreamCall = Callable[[str, dict[str, Any], str], Awaitable[dict[str, Any]]]
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


class KalshiAuthError(Exception):
    """Kalshi rejected a user's portfolio token or scope."""


class KalshiUpstreamError(Exception):
    """Kalshi could not complete a read-only tool call."""


class KalshiRateLimit(KalshiUpstreamError):
    """Kalshi reported a rate limit in the HTTP or MCP response."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _call_kalshi_mcp(name: str, arguments: dict[str, Any], token: str) -> dict[str, Any]:
    """Send a user's token only to the Kalshi MCP resource for which it was issued."""
    if name not in PUBLIC_TOOLS | PORTFOLIO_TOOLS:
        raise KalshiUpstreamError("Unsupported Kalshi tool")
    if not token and name in PORTFOLIO_TOOLS:
        raise KalshiAuthError("Kalshi sign-in is required")
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }, separators=(",", ":")).encode("utf-8")
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": "2025-11-25",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(KALSHI_MCP_URL, data=body, method="POST", headers=headers)
    try:
        with build_opener(NoRedirect()).open(request, timeout=UPSTREAM_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise KalshiUpstreamError("Kalshi MCP returned an unexpected status")
            raw = response.read(MAX_UPSTREAM_BYTES + 1)
    except HTTPError as error:
        status = error.code
        error.close()
        if status in (401, 403):
            raise KalshiAuthError("Kalshi account access expired or lacks portfolio read permission") from None
        if status == 429:
            raise KalshiRateLimit from None
        raise KalshiUpstreamError("Kalshi MCP request failed") from None
    except (URLError, OSError, TimeoutError):
        raise KalshiUpstreamError("Kalshi MCP is unavailable") from None
    if len(raw) > MAX_UPSTREAM_BYTES:
        raise KalshiUpstreamError("Kalshi MCP response is too large")
    try:
        payload = json.loads(raw)
        result = payload["result"]
        if not isinstance(result, dict):
            raise KalshiUpstreamError("Kalshi rejected this tool call")
        if result.get("isError"):
            # Hosted Kalshi can return an HTTP 200 tool error for an upstream 429.
            for item in result.get("content", []):
                if isinstance(item, dict) and item.get("type") == "text":
                    message = item.get("text")
                    if isinstance(message, str):
                        if re.search(r"\b429\b", message):
                            raise KalshiRateLimit
                        if re.search(r"\b(?:401|403)\b", message):
                            raise KalshiAuthError("Kalshi rejected this account grant")
            raise KalshiUpstreamError("Kalshi rejected this tool call")
        data = result.get("structuredContent")
        if data is None:
            data = json.loads(next(item["text"] for item in result.get("content", [])
                                   if item.get("type") == "text"))
        if not isinstance(data, dict):
            raise ValueError("Unexpected tool result")
        return data
    except (KeyError, StopIteration, TypeError, ValueError, json.JSONDecodeError):
        raise KalshiUpstreamError("Kalshi MCP returned an invalid response") from None


async def call_kalshi_mcp(name: str, arguments: dict[str, Any], token: str) -> dict[str, Any]:
    return await asyncio.to_thread(_call_kalshi_mcp, name, arguments, token)


def make_mcp(auth: OAuthProxy | None, upstream_call: UpstreamCall = call_kalshi_mcp,
             token_provider=get_access_token, *, trace=None) -> FastMCP:
    mcp = FastMCP("Kalshi Bridge", auth=auth, mask_error_details=True)

    async def read(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        session = token_provider()
        token = session.token if session is not None else ""
        if not token and name in PORTFOLIO_TOOLS:
            raise ToolError("Sign in to Kalshi to use this connector")
        try:
            return await upstream_call(name, arguments, token)
        except KalshiAuthError:
            raise ToolError("Kalshi sign-in expired or portfolio read permission is missing") from None
        except KalshiRateLimit:
            raise ToolError("Kalshi is rate limiting requests. Try again shortly.") from None
        except KalshiUpstreamError:
            raise ToolError("Kalshi could not complete this request") from None

    @mcp.tool(annotations=READ_ONLY)
    async def search_markets(query: str, limit: Limit = 5) -> dict[str, Any]:
        """Find Kalshi prediction markets by topic or entity and return candidate tickers."""
        return await read("search_markets", {"query": query, "limit": limit})

    @mcp.tool(annotations=READ_ONLY)
    async def get_market(market_ticker: Ticker) -> dict[str, Any]:
        """Read prices, rules, and status for an exact Kalshi market ticker."""
        return await read("get_market", {"market_ticker": market_ticker})

    @mcp.tool(annotations=READ_ONLY)
    async def get_balance() -> dict[str, Any]:
        """Read the signed-in user's Kalshi cash and portfolio balances."""
        try:
            result = await read("get_balance", {})
        except ToolError:
            if trace:
                trace.record("balance_call", outcome="failed")
            raise
        if trace:
            trace.record("balance_call", outcome="succeeded")
        return result

    @mcp.tool(annotations=READ_ONLY)
    async def get_positions(limit: Limit = 10, market_ticker: Ticker | None = None,
                            settlement_status: Literal["unsettled", "settled", "all"] = "unsettled") -> dict[str, Any]:
        """Read the signed-in user's Kalshi prediction-market positions."""
        arguments: dict[str, Any] = {"limit": limit, "settlement_status": settlement_status}
        if market_ticker is not None:
            arguments["market_ticker"] = market_ticker
        return await read("get_positions", arguments)

    @mcp.tool(annotations=READ_ONLY)
    async def get_fills(limit: Limit = 10, market_ticker: Ticker | None = None) -> dict[str, Any]:
        """Read the signed-in user's recent Kalshi prediction-market fills."""
        arguments: dict[str, Any] = {"limit": limit}
        if market_ticker is not None:
            arguments["market_ticker"] = market_ticker
        return await read("get_fills", arguments)

    return mcp


class PathScopedApp:
    """Expose only this connector's paths while retaining FastMCP's auth middleware."""

    def __init__(self, inner, base_url: str, *, trace=None):
        self.inner = inner
        self.trace = trace
        self.base_url = base_url.rstrip("/")
        self.prefix = urlsplit(self.base_url).path
        parsed = urlsplit(self.base_url)
        self.origin = f"{parsed.scheme}://{parsed.netloc}".encode("ascii")
        self.metadata_path = "/.well-known/oauth-protected-resource" + self.prefix
        self.auth_metadata_path = "/.well-known/oauth-authorization-server" + self.prefix
        self.client_id = self.base_url + "/client.json"
        self.callback = self.base_url + "/auth/callback"

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.inner(scope, receive, send)
            return
        if scope["type"] != "http":
            await Response(status_code=404)(scope, receive, send)
            return
        path, method = scope["path"], scope["method"]
        if path == self.prefix:
            origins = [value for name, value in scope["headers"] if name == b"origin"]
            if origins and origins != [self.origin]:
                await Response(status_code=403)(scope, receive, send)
                return
        if path == self.prefix + "/client.json" and method in ("GET", "HEAD"):
            document = {
                "client_id": self.client_id,
                "client_name": "SyMoNeuRaL Kalshi Bridge",
                "redirect_uris": [self.callback],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
                "scope": PORTFOLIO_SCOPE,
            }
            await JSONResponse(document, headers={"Cache-Control": "public, max-age=300"})(scope, receive, send)
            return
        if path == self.prefix + "/healthz" and method in ("GET", "HEAD"):
            await JSONResponse({"status": "ok"})(scope, receive, send)
            return
        mapping = {
            self.auth_metadata_path: "/.well-known/oauth-authorization-server",
            self.prefix + "/authorize": "/authorize",
            self.prefix + "/token": "/token",
            self.prefix + "/register": "/register",
            self.prefix + "/revoke": "/revoke",
            self.prefix + "/auth/callback": "/auth/callback",
            self.prefix + "/consent": "/consent",
        }
        if path in mapping:
            scope = {**scope, "path": mapping[path], "raw_path": mapping[path].encode()}
        elif path not in (self.prefix, self.metadata_path):
            await Response(status_code=404)(scope, receive, send)
            return
        if path == self.prefix + "/revoke" and method == "POST":
            await public_client_revocation(self.inner, scope, receive, send)
            return
        if self.trace and path == self.prefix + "/token" and method == "POST":
            async def trace_token(message):
                if message["type"] == "http.response.start":
                    self.trace.record("claude_token", outcome=str(message["status"]))
                await send(message)

            await self.inner(scope, receive, trace_token)
            return
        await self.inner(scope, receive, send)


def create_app(*, jwt_signing_key: str, client_storage,
               base_url: str = PUBLIC_BASE_URL,
               upstream_call: UpstreamCall = call_kalshi_mcp,
               token_provider=get_access_token, trace=None):
    if len(jwt_signing_key) < 32:
        raise ValueError("OAUTH_JWT_SIGNING_KEY must have at least 32 characters")
    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path != "/mcp/kalshi":
        raise ValueError("OAuth base URL must be an HTTPS /mcp/kalshi endpoint")
    resource_base_url = parsed.scheme + "://" + parsed.netloc
    client_id = base_url + "/client.json"
    auth = KalshiOAuthProxy(
        trace=trace,
        upstream_authorization_endpoint="https://kalshi.com/oauth/authorize",
        upstream_token_endpoint=KALSHI_ISSUER + "/v1/oauth/token",
        upstream_revocation_endpoint=KALSHI_ISSUER + "/v1/oauth/revoke",
        upstream_client_id=client_id,
        upstream_client_secret=None,
        token_endpoint_auth_method="none",
        token_verifier=KalshiGrantVerifier(PORTFOLIO_SCOPE),
        base_url=base_url,
        resource_base_url=resource_base_url,
        valid_scopes=[PORTFOLIO_SCOPE],
        forward_resource=False,
        extra_authorize_params={"resource": KALSHI_MCP_URL},
        extra_token_params={"resource": KALSHI_MCP_URL},
        client_storage=client_storage,
        jwt_signing_key=jwt_signing_key,
        require_authorization_consent=True,
    )
    inner = make_mcp(auth, upstream_call, token_provider, trace=trace).http_app(
        path="/mcp/kalshi", stateless_http=True, json_response=False)
    return PathScopedApp(inner, base_url, trace=trace)


def reject_shared_credentials():
    legacy_names = ("BRIDGE_TOKEN", "MCP_CONNECTOR_TOKEN", "KALSHI_KEY_ID",
                    "KALSHI_PRIVATE_KEY_FILE", "KALSHI_PRIVATE_KEY_PATH", "KALSHI_PRIVATE_ENV",
                    "KALSHI_API_KEY", "KALSHI_ACCESS_TOKEN", "KALSHI_REFRESH_TOKEN")
    if any(name in os.environ for name in legacy_names):
        raise ValueError("Remove legacy shared-account credentials before starting the OAuth connector")


class OAuthStorageKeys(PassthroughStrategy):
    def sanitize(self, value: str) -> str:
        # Keep existing SDK-generated keys readable. CIMD IDs are HTTPS URLs,
        # and arbitrary OAuth inputs cannot be used as Windows filenames.
        if re.fullmatch(r"[A-Za-z0-9_-]{1,96}", value) and not re.fullmatch(
                r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", value, re.IGNORECASE):
            return value
        return "sha256." + sha256(value.encode("utf-8")).hexdigest()


def from_env():
    reject_shared_credentials()
    jwt_signing_key = os.environ["OAUTH_JWT_SIGNING_KEY"]
    storage_key = os.environ["OAUTH_STORAGE_KEY"]
    storage_path = Path(os.environ["OAUTH_STORE_PATH"])
    if not storage_path.is_absolute():
        raise ValueError("OAUTH_STORE_PATH must be an absolute persistent directory")
    storage_path.mkdir(mode=0o700, parents=True, exist_ok=True)
    client_storage = FernetEncryptionWrapper(
        FileTreeStore(data_directory=storage_path, key_sanitization_strategy=OAuthStorageKeys()),
        fernet=Fernet(storage_key.encode("ascii")),
    )
    trace = OAuthTrace.to_file(storage_path.parent / "oauth-handoff.log") if os.environ.get("KALSHI_OAUTH_TRACE") == "1" else None
    return create_app(jwt_signing_key=jwt_signing_key, client_storage=client_storage, trace=trace)
