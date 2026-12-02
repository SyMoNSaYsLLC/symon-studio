import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastmcp import Client
from fastmcp.server.auth import AccessToken
from key_value.aio.stores.memory import MemoryStore
from starlette.testclient import TestClient

from bridge.oauth_server import (
    KALSHI_MCP_URL,
    PORTFOLIO_SCOPE,
    KalshiAuthError,
    KalshiTokenVerifier,
    _call_kalshi_mcp,
    create_app,
    from_env,
    make_mcp,
)


class BridgeHTTPTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(jwt_signing_key="x" * 64, client_storage=MemoryStore())
        self.client = self.enterContext(TestClient(self.app))
        self.request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "get_balance", "arguments": {}}}

    def test_unauthenticated_account_read_is_denied(self):
        response = self.client.post("/mcp/kalshi", json=self.request,
                                    headers={"Accept": "application/json, text/event-stream"})
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("balance", response.text.lower())
        self.assertIn("read::mcp_portfolio", response.headers["WWW-Authenticate"])
        invalid = self.client.post("/mcp/kalshi", json=self.request,
                                   headers={"Accept": "application/json, text/event-stream",
                                            "Authorization": "Bearer invalid"})
        self.assertEqual(invalid.status_code, 401)

    def test_oauth_discovery_and_client_document(self):
        protected = self.client.get("/.well-known/oauth-protected-resource/mcp/kalshi")
        self.assertEqual(protected.status_code, 200)
        self.assertEqual(protected.json()["resource"], "https://symoneural.com/mcp/kalshi")
        self.assertEqual(protected.json()["authorization_servers"],
                         ["https://symoneural.com/mcp/kalshi"])
        metadata = self.client.get("/.well-known/oauth-authorization-server/mcp/kalshi")
        self.assertEqual(metadata.status_code, 200)
        self.assertEqual(metadata.json()["authorization_endpoint"],
                         "https://symoneural.com/mcp/kalshi/authorize")
        self.assertEqual(metadata.json()["token_endpoint"],
                         "https://symoneural.com/mcp/kalshi/token")
        client = self.client.get("/mcp/kalshi/client.json")
        self.assertEqual(client.status_code, 200)
        self.assertEqual(client.json()["client_id"], "https://symoneural.com/mcp/kalshi/client.json")
        self.assertEqual(client.json()["redirect_uris"],
                         ["https://symoneural.com/mcp/kalshi/auth/callback"])
        self.assertEqual(client.json()["scope"], PORTFOLIO_SCOPE)
        self.assertEqual(self.client.get("/mcp/kalshi/healthz").json(), {"status": "ok"})
        self.assertEqual(self.client.get("/authorize").status_code, 404)

    def test_claude_can_register_a_public_oauth_client(self):
        response = self.client.post("/mcp/kalshi/register", json={
            "client_name": "Claude test",
            "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertTrue(response.json()["client_id"])

    def test_legacy_credentials_cannot_start_server(self):
        with patch.dict(os.environ, {"BRIDGE_TOKEN": "old"}):
            with self.assertRaisesRegex(ValueError, "legacy shared-account"):
                from_env()
        with self.assertRaisesRegex(ValueError, "at least 32"):
            create_app(jwt_signing_key="short", client_storage=MemoryStore())

    def test_server_reads_secrets_from_environment(self):
        with tempfile.TemporaryDirectory() as storage:
            with patch.dict(os.environ, {
                "OAUTH_JWT_SIGNING_KEY": "j" * 64,
                "OAUTH_STORAGE_KEY": Fernet.generate_key().decode(),
                "OAUTH_STORE_PATH": storage,
            }, clear=True):
                app = from_env()
            with TestClient(app) as client:
                self.assertEqual(client.get("/mcp/kalshi/healthz").status_code, 200)
                response = client.post("/mcp/kalshi/register", json={
                    "client_name": "Encrypted registration marker",
                    "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
                })
                self.assertEqual(response.status_code, 201, response.text)
            disk_contents = b"".join(path.read_bytes() for path in Path(storage).rglob("*")
                                     if path.is_file())
            self.assertTrue(disk_contents)
            self.assertNotIn(b"Encrypted registration marker", disk_contents)

    def test_upstream_call_uses_only_kalshi_mcp_resource(self):
        test_case = self

        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size):
                return b'{"result":{"structuredContent":{"balance":1}}}'

        class FakeOpener:
            def open(self, request, timeout):
                test_case.assertEqual(request.full_url, KALSHI_MCP_URL)
                test_case.assertEqual(request.get_header("Authorization"), "Bearer alice-token")
                return FakeResponse()

        with patch("bridge.oauth_server.build_opener", return_value=FakeOpener()):
            self.assertEqual(_call_kalshi_mcp("get_balance", {}, "alice-token"), {"balance": 1})


class BridgeToolsTest(unittest.IsolatedAsyncioTestCase):
    async def test_five_read_only_tools_use_the_current_users_token(self):
        seen = []
        current = {"token": "alice-token"}

        async def upstream(name, arguments, token):
            seen.append((name, arguments, token))
            return {"tool": name, "user": token}

        mcp = make_mcp(None, upstream_call=upstream,
                       token_provider=lambda: AccessToken(
                           token=current["token"], client_id="test", scopes=[PORTFOLIO_SCOPE]))
        async with Client(mcp) as client:
            tools = await client.list_tools()
            self.assertEqual({tool.name for tool in tools},
                             {"search_markets", "get_market", "get_balance", "get_positions", "get_fills"})
            await client.call_tool("search_markets", {"query": "election", "limit": 1})
            await client.call_tool("get_market", {"market_ticker": "KXTEST-1"})
            await client.call_tool("get_balance")
            current["token"] = "bob-token"
            await client.call_tool("get_positions", {"limit": 1})
            await client.call_tool("get_fills", {"limit": 1})
        self.assertEqual([row[2] for row in seen],
                         ["alice-token"] * 3 + ["bob-token"] * 2)
        self.assertEqual([row[0] for row in seen],
                         ["search_markets", "get_market", "get_balance", "get_positions", "get_fills"])

    async def test_verifier_requires_a_successful_kalshi_account_read(self):
        async def denied(name, arguments, token):
            self.assertEqual((name, arguments, token), ("get_balance", {}, "invalid"))
            raise KalshiAuthError("denied")

        self.assertIsNone(await KalshiTokenVerifier(denied).verify_token("invalid"))


if __name__ == "__main__":
    unittest.main()
