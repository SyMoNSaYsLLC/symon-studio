"""Narrow compatibility and privacy controls for the pinned FastMCP OAuth proxy."""

from contextlib import asynccontextmanager
from contextvars import ContextVar
import logging
import time
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx2
from fastmcp.server.auth import AccessToken, OAuthProxy, TokenVerifier
from fastmcp.server.auth.oauth_proxy.models import UpstreamTokenSet
from fastmcp.server.auth.oauth_proxy.revocation import RevocableAccessToken
from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse

from .consent_ui import ConsentFields, render_browser_handoff, render_consent, render_consent_error
from .oauth_trace import OAuthTrace


MAX_REVOCATION_FORM_BYTES = 16 * 1024
_revocation_outcome: ContextVar[dict[str, bool] | None] = ContextVar(
    "kalshi_revocation_outcome", default=None,
)
_callback_trace: ContextVar[dict[str, str] | None] = ContextVar("kalshi_callback_trace", default=None)
_stored_grant: ContextVar[UpstreamTokenSet | None] = ContextVar("kalshi_stored_grant", default=None)
_logger = logging.getLogger(__name__)


class KalshiGrantVerifier(TokenVerifier):
    """Validate the grant obtained by the proxy's own OAuth exchange."""

    def __init__(self, scope: str):
        super().__init__(required_scopes=[scope])
        self.scope = scope

    async def verify_token(self, token: str) -> AccessToken | None:
        grant = _stored_grant.get()
        if (grant is None or not token or grant.access_token != token
                or grant.token_type.casefold() != "bearer"
                or grant.expires_at <= time.time() or self.scope not in grant.scope.split()):
            return None
        return AccessToken(token=token, client_id=grant.client_id, scopes=[self.scope],
                           expires_at=int(grant.expires_at))


class KalshiOAuthProxy(OAuthProxy):
    def __init__(self, *, trace=None, **kwargs):
        # FastMCP 4.2.6 logs authorization codes and provider exceptions even
        # at error level. Use this bridge's fixed diagnostics for that boundary.
        logging.getLogger(OAuthProxy.__module__).disabled = True
        logging.getLogger("fastmcp.server.auth.oauth_proxy.consent").disabled = True
        self.trace = trace
        super().__init__(**kwargs)

    async def load_access_token(self, token: str) -> AccessToken | None:
        marker = _stored_grant.set(None)
        try:
            return await super().load_access_token(token)
        finally:
            _stored_grant.reset(marker)

    def _get_verification_token(self, upstream_token_set: UpstreamTokenSet) -> str | None:
        # FastMCP already verified the bridge bearer and loaded its encrypted
        # grant. Kalshi checks the grant again when it serves the requested tool.
        _stored_grant.set(upstream_token_set)
        return super()._get_verification_token(upstream_token_set)

    async def _handle_consent(self, request):
        response = await super()._handle_consent(request)
        if request.method == "POST" and response.status_code == 302:
            location = response.headers.get("location", "")
            target = urlsplit(location)
            if (target.scheme, target.netloc, target.path) == ("https", "kalshi.com", "/oauth/authorize"):
                surface = OAuthTrace.surface(request)
                mobile = surface in ("ios", "android")
                if self.trace:
                    form = await request.form()  # The SDK already parsed and validated this form.
                    stage = "kalshi_browser_handoff" if mobile else "kalshi_redirect"
                    self.trace.record(stage, flow=self.trace.flow(str(form.get("txn_id", ""))),
                                      surface=surface, outcome="200" if mobile else "302")
                if mobile:
                    return render_browser_handoff(response, location, surface)
        if not isinstance(response, HTMLResponse):
            return response
        if response.status_code in (400, 403):
            return render_consent_error(response)
        if request.method != "GET" or response.status_code != 200:
            return response

        form = ConsentFields()
        form.feed(response.body.decode("utf-8"))
        if set(form.fields) != {"txn_id", "csrf_token", "submit"} or not all(form.fields.values()):
            return response
        # The SDK creates the form and cookies and validates POSTs. Read the
        # already-issued transaction and client again only for display.
        transaction = await self._transaction_store.get(key=form.fields["txn_id"])
        if transaction is None:
            return response
        return render_consent(response, form.fields, transaction, await self.get_client(transaction.client_id))

    async def _handle_idp_callback(self, request):
        tags = None
        if self.trace:
            query = request.query_params
            tags = {"flow": self.trace.flow(query.get("state")), "surface": self.trace.surface(request)}
            reply = "provider_error" if "error" in query else "code_present" if query.get("code") else "no_code"
            self.trace.record("kalshi_callback", outcome=reply, **tags)
        if "error" in request.query_params:
            error = request.query_params["error"]
            if error not in {"access_denied", "invalid_request", "server_error", "temporarily_unavailable"}:
                error = "server_error"
            query = {"error": error}
            if "state" in request.query_params:
                query["state"] = request.query_params["state"]
            request = Request({**request.scope, "query_string": urlencode(query).encode("ascii")}, request.receive)
        marker = _callback_trace.set(tags)
        try:
            response = await super()._handle_idp_callback(request)
        finally:
            _callback_trace.reset(marker)
        if tags is not None:
            self.trace.record("callback_response", outcome=str(response.status_code), **tags)
            target = urlsplit(response.headers.get("location", ""))
            if (target.scheme, target.hostname, target.path) == ("https", "claude.ai", "/api/mcp/auth_callback"):
                self.trace.record("claude_redirect", outcome="provider_error" if "error" in query else "302", **tags)
        if response.status_code >= 400:
            return PlainTextResponse(
                "Kalshi authorization could not be completed. Start a new sign-in.",
                status_code=response.status_code,
                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
            )
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def _verify_consent_binding_cookie(self, request, txn_id, expected_token):
        matched = super()._verify_consent_binding_cookie(request, txn_id, expected_token)
        if (tags := _callback_trace.get()) is not None:
            self.trace.record("browser_binding", outcome="matched" if matched else "rejected", **tags)
        return matched

    @asynccontextmanager
    async def _upstream_oauth_client(self):
        tags = _callback_trace.get()
        if tags is not None:
            self.trace.record("provider_exchange", outcome="started", **tags)
        try:
            async with super()._upstream_oauth_client() as client:
                yield client
        except Exception:
            if tags is not None:
                self.trace.record("provider_exchange", outcome="failed", **tags)
            raise
        if tags is not None:
            self.trace.record("provider_exchange", outcome="succeeded", **tags)

    async def exchange_authorization_code(self, client, authorization_code):
        # This hook runs after the SDK validates the client and PKCE. The
        # token-route status separately covers any failure before this point.
        try:
            grant = await super().exchange_authorization_code(client, authorization_code)
        except Exception:
            if self.trace:
                self.trace.record("client_code_exchange", outcome="failed")
            raise
        if self.trace:
            self.trace.record("client_code_exchange", outcome="succeeded")
        return grant

    async def revoke_token(self, token):
        if isinstance(token, RevocableAccessToken) and not token.upstream_live:
            # The SDK verifies the bridge JWT and checks downstream ownership
            # before calling this hook. A failed portfolio probe is not proof
            # that the stored upstream access credential has been revoked.
            mapping = await self._jti_mapping_store.get(key=token.fastmcp_jti)
            if mapping is not None:
                stored = await self._upstream_token_store.get(key=mapping.upstream_token_id)
                if stored is not None and stored.access_token:
                    token = token.model_copy(update={"token": stored.access_token, "upstream_live": True})
        await super().revoke_token(token)

    async def _revoke_upstream(self, upstream_token: str):
        # Keep FastMCP's local grant teardown even when Kalshi cannot revoke.
        # This bridge is a public client and sends only its own Client ID.
        failed = False
        try:
            async with httpx2.AsyncClient(timeout=10, follow_redirects=False, trust_env=False) as client:
                response = await client.post(
                    self._upstream_revocation_endpoint,
                    data={"token": upstream_token, "client_id": self._upstream_client_id},
                )
            failed = not 200 <= response.status_code < 300
        except httpx2.HTTPError:
            failed = True
        if failed:
            outcome = _revocation_outcome.get()
            if outcome is not None:
                outcome["failed"] = True
            _logger.warning("Kalshi upstream revocation was not confirmed")


async def public_client_revocation(app, scope, receive, send):
    """Accept RFC 7009's optional secret and keep the SDK's client/token checks."""
    request = Request(scope, receive)
    media_types = request.headers.getlist("content-type")
    if media_types and (len(media_types) != 1
                        or media_types[0].partition(";")[0].strip().lower() != "application/x-www-form-urlencoded"):
        await JSONResponse({"error": "invalid_request"}, status_code=415)(scope, receive, send)
        return
    if media_types:
        buffer = bytearray()
        try:
            async for chunk in request.stream():
                if len(buffer) + len(chunk) > MAX_REVOCATION_FORM_BYTES:
                    await JSONResponse({"error": "invalid_request"}, status_code=413)(scope, receive, send)
                    return
                buffer.extend(chunk)
        except ClientDisconnect:
            return
        try:
            form = parse_qsl(buffer.decode("utf-8"), keep_blank_values=True, max_num_fields=32)
        except ValueError:
            await JSONResponse({"error": "invalid_request"}, status_code=400)(scope, receive, send)
            return
        names = [name for name, _ in form]
        if len(names) != len(set(names)):
            await JSONResponse({"error": "invalid_request"}, status_code=400)(scope, receive, send)
            return
        if "client_secret" not in names:
            buffer.extend(b"&client_secret=" if buffer else b"client_secret=")
        body = bytes(buffer)
        headers = [(name, value) for name, value in scope["headers"] if name != b"content-length"]
        headers.append((b"content-length", str(len(body)).encode("ascii")))
        scope = {**scope, "headers": headers}
        original_receive = receive

        async def replay_body():
            nonlocal body
            if body is None:
                return await original_receive()
            message = {"type": "http.request", "body": body, "more_body": False}
            body = None
            return message

        receive = replay_body

    # A mutable per-request result also survives a Starlette task boundary.
    outcome = {"failed": False}
    state = _revocation_outcome.set(outcome)

    async def check_status(message):
        if message["type"] == "http.response.start" and message["status"] == 200 and outcome["failed"]:
            message = {**message, "status": 503}
        await send(message)

    try:
        await app(scope, receive, check_status)
    finally:
        _revocation_outcome.reset(state)
