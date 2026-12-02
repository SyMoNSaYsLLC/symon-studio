"""Verify fixed Kalshi transport configuration and the SDK OAuth handshake offline."""

import base64
from contextlib import redirect_stderr
import hashlib
from io import StringIO
import json
from pathlib import Path
import secrets
import sys
import unittest
import warnings
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx2
from fastmcp import Client
from fastmcp.client.auth import OAuth
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport
from mcp.shared.auth import AuthorizationCodeResult

from bridge import connect

URL = "https://symoneural.com/mcp/kalshi"
PATH = "/mcp/kalshi"
PROTECTED = "/.well-known/oauth-protected-resource" + PATH
ISSUER = "/.well-known/oauth-authorization-server" + PATH
SCOPE = "read::mcp_portfolio"


def remote_transport(settings):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Using in-memory token storage.*")
        return connect.select_transport(settings)


class TransportSelectionTest(unittest.TestCase):
    def test_stdio_uses_only_the_fixed_local_child(self):
        transport = connect.select_transport({"transport": "stdio"})
        self.assertIsInstance(transport, StdioTransport)
        self.assertEqual(Path(transport.command).resolve(), Path(sys.executable).resolve())
        self.assertFalse(transport.keep_alive)
        script = Path(connect.__file__).resolve().with_name("stdio.py")
        self.assertEqual(transport.args, ["-I", "-B", str(script)])
        self.assertEqual(transport.cwd, str(script.parents[1]))

    def test_canonical_remote_endpoint_uses_sdk_oauth(self):
        transport = remote_transport({"url": URL})
        self.assertIsInstance(transport, StreamableHttpTransport)
        self.assertEqual(transport.url, URL)
        self.assertIsInstance(transport.auth, OAuth)

    def test_explicit_loopback_https_stays_on_the_http_transport(self):
        url = "https://127.0.0.1:8787/mcp/kalshi"
        transport = remote_transport({"url": url})
        self.assertIsInstance(transport, StreamableHttpTransport)
        self.assertEqual(transport.url, url)
        self.assertIsInstance(transport.auth, OAuth)

    def test_rejects_insecure_or_ambiguous_settings(self):
        for settings in (
            {},
            {"transport": "sse"},
            {"transport": "stdio", "url": URL},
            {"transport": "stdio", "command": "python"},
            {"transport": "stdio", "args": []},
            {"url": URL, "headers": {}},
            {"url": URL, "auth": "oauth"},
            {"url": "http://symoneural.com/mcp/kalshi"},
            {"url": "file:///tmp/transport"},
            {"url": "https:///mcp/kalshi"},
            {"url": "https://symoneural.com:0/mcp/kalshi"},
            {"url": "https://fixture@symoneural.com/mcp/kalshi"},
            {"url": "https://sy moneural.com/mcp/kalshi"},
            {"url": URL + "?unexpected=1"},
            {"url": URL + "#unexpected"},
        ):
            with self.subTest(fields=sorted(settings)):
                with self.assertRaises(ValueError):
                    connect.select_transport(settings)

    def test_remote_connect_failure_never_launches_stdio(self):
        stderr = StringIO()
        with (patch.object(sys, "argv", ["connect.py", "fixture.json"]),
              patch.object(Path, "read_text", return_value=json.dumps({"url": URL})),
              patch.object(connect, "Client", side_effect=OSError("offline fixture")) as client,
              patch.object(StdioTransport, "__init__", side_effect=AssertionError("unexpected fallback")),
              redirect_stderr(stderr), self.assertRaises(SystemExit) as exited):
            connect.main()
        self.assertEqual(exited.exception.code, 1)
        self.assertIn("Streamable HTTP/OAuth connection", stderr.getvalue())
        client.assert_called_once()
        self.assertIsInstance(client.call_args.args[0], StreamableHttpTransport)


class TransportOAuthTest(unittest.IsolatedAsyncioTestCase):
    async def test_selected_remote_oauth_adapter_with_no_browser_or_network(self):
        client_id = "offline-client"
        fixture_code = secrets.token_urlsafe(32)
        bridge_token = secrets.token_urlsafe(32)
        auth_callback = None
        challenge = None
        requests = []
        rpc_methods = []

        async def redirect(_oauth, link):
            nonlocal auth_callback, challenge
            url = urlsplit(link)
            self.assertEqual((url.scheme, url.hostname, url.path), ("https", "symoneural.com", PATH + "/authorize"))
            params = parse_qs(url.query)
            self.assertEqual(params["code_challenge_method"], ["S256"])
            self.assertEqual(params["client_id"], [client_id])
            challenge = params["code_challenge"][0]
            auth_callback = AuthorizationCodeResult(code=fixture_code, state=params["state"][0], iss=URL)

        async def callback(_oauth):
            self.assertIsNotNone(auth_callback)
            return auth_callback

        def serve(request):
            self.assertEqual((request.url.scheme, request.url.host), ("https", "symoneural.com"))
            path = request.url.path
            requests.append((request.method, path))

            if path == PROTECTED:
                return httpx2.Response(200, json={
                    "resource": URL, "authorization_servers": [URL], "scopes_supported": [SCOPE],
                })
            if path == ISSUER:
                return httpx2.Response(200, json={
                    "issuer": URL, "authorization_endpoint": URL + "/authorize",
                    "token_endpoint": URL + "/token", "registration_endpoint": URL + "/register",
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code", "refresh_token"],
                    "token_endpoint_auth_methods_supported": ["none"],
                    "code_challenge_methods_supported": ["S256"], "scopes_supported": [SCOPE],
                })
            if path == PATH + "/register":
                registration = json.loads(request.content)
                self.assertEqual(registration["token_endpoint_auth_method"], "none")
                return httpx2.Response(201, json={**registration, "client_id": client_id})
            if path == PATH + "/token":
                form = parse_qs(request.content.decode())
                self.assertEqual(form["grant_type"], ["authorization_code"])
                self.assertTrue(form["code"] == [fixture_code])
                verifier = form["code_verifier"][0].encode()
                verifier_challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).rstrip(b"=").decode()
                self.assertTrue(verifier_challenge == challenge)
                self.assertNotIn("client_secret", form)
                return httpx2.Response(200, json={"access_token": bridge_token, "token_type": "Bearer",
                                                  "expires_in": 300, "scope": SCOPE})
            self.assertEqual(path, PATH)
            if request.method == "GET":
                return httpx2.Response(405)
            self.assertEqual(request.method, "POST")
            if "Authorization" not in request.headers:
                return httpx2.Response(401, headers={"WWW-Authenticate":
                    f'Bearer resource_metadata="https://symoneural.com{PROTECTED}", scope="{SCOPE}"'})
            self.assertTrue(request.headers["Authorization"] == "Bearer " + bridge_token)
            body = json.loads(request.content)
            method = body["method"]
            rpc_methods.append(method)
            if "id" not in body:
                return httpx2.Response(202)
            if method == "initialize":
                result = {"protocolVersion": body["params"]["protocolVersion"], "capabilities": {"tools": {}},
                          "serverInfo": {"name": "Kalshi OAuth fixture", "version": "1"}}
            elif method == "tools/list":
                result = {"tools": [{"name": "get_balance", "inputSchema": {"type": "object"}}]}
            else:
                self.assertEqual(method, "tools/call")
                self.assertEqual(body["params"]["name"], "get_balance")
                result = {"content": [{"type": "text", "text": "synthetic portfolio marker"}]}
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

        def fixture_client(**kwargs):
            kwargs.update(follow_redirects=False, trust_env=False, transport=httpx2.MockTransport(serve))
            return httpx2.AsyncClient(**kwargs)

        # OAuth binds these public callbacks when the selected transport is constructed.
        with patch.object(OAuth, "redirect_handler", redirect), patch.object(OAuth, "callback_handler", callback):
            transport = remote_transport({"url": URL})
            transport.httpx_client_factory = fixture_client
            transport.auth.httpx_client_factory = fixture_client
            async with Client(transport, mode="legacy", timeout=5, init_timeout=5) as client:
                tools = await client.list_tools()
                self.assertEqual({tool.name for tool in tools}, {"get_balance"})
                result = await client.call_tool("get_balance", {})
                self.assertEqual(result.content[0].text, "synthetic portfolio marker")

        self.assertIn(("GET", PROTECTED), requests)
        self.assertIn(("GET", ISSUER), requests)
        self.assertIn(("POST", PATH + "/register"), requests)
        self.assertIn(("POST", PATH + "/token"), requests)
        self.assertEqual(rpc_methods, ["initialize", "notifications/initialized", "tools/list", "tools/call"])


if __name__ == "__main__":
    unittest.main()
