"""In-process HTTPS transport fixture. No live service or real credentials are used."""
import asyncio
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from services.connectors.client import Connectors, Vault
from studio_app.store import Store


class SignIn(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_pkce_and_authenticated_call(self):
        issuer = "https://issuer.example.invalid"
        resource = "https://tools.example.invalid/mcp"
        callback_url = ""
        token = "offline-test-access-token"
        challenge = ""
        calls = []

        def respond(req):
            nonlocal callback_url
            if str(req.url) == resource:
                if req.headers.get("authorization") != "Bearer " + token:
                    return httpx.Response(401, headers={"WWW-Authenticate":
                        'Bearer resource_metadata="https://tools.example.invalid/.well-known/oauth-protected-resource"'})
                msg = json.loads(req.content)
                method = msg["method"]
                if method.startswith("notifications/"):
                    return httpx.Response(202)
                if method == "initialize":
                    result = {"protocolVersion":msg["params"]["protocolVersion"],"capabilities":{"tools":{}},
                              "serverInfo":{"name":"test fixture","version":"1"}}
                elif method == "tools/list":
                    result = {"tools":[{"name":"read_fixture","inputSchema":{"type":"object"}}]}
                elif method == "tools/call":
                    calls.append(msg["params"]["name"])
                    result = {"content":[{"type":"text","text":"fixture data"}]}
                else:
                    self.fail(method)
                return httpx.Response(200,json={"jsonrpc":"2.0","id":msg["id"],"result":result})
            if "oauth-protected-resource" in req.url.path:
                return httpx.Response(200,json={"resource":resource,"authorization_servers":[issuer]})
            if "oauth-authorization-server" in req.url.path:
                return httpx.Response(200,json={"issuer":issuer,"authorization_endpoint":issuer+"/authorize",
                    "token_endpoint":issuer+"/token","registration_endpoint":issuer+"/register",
                    "response_types_supported":["code"],"code_challenge_methods_supported":["S256"]})
            if req.url.path == "/register":
                metadata = json.loads(req.content)
                callback_url = metadata["redirect_uris"][0]
                return httpx.Response(201,json=metadata | {"client_id":"studio-fixture"})
            if req.url.path == "/token":
                fields = parse_qs(req.content.decode())
                actual = base64.urlsafe_b64encode(hashlib.sha256(fields["code_verifier"][0].encode()).digest())
                self.assertEqual(actual.decode().rstrip("="), challenge)
                self.assertEqual(fields["redirect_uri"][0], callback_url)
                return httpx.Response(200,json={"access_token":token,"token_type":"Bearer","expires_in":3600})
            return httpx.Response(404)

        real_client = httpx.AsyncClient
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp)/"fixture.sqlite3")
            cid = store.add(resource)
            links = Connectors(store)
            def mock_client(**kwargs):
                return real_client(transport=httpx.MockTransport(respond), **kwargs)
            with patch("services.connectors.client.httpx.AsyncClient",mock_client):
                links.start(cid)
                for _ in range(150):
                    if cid in links.signins or links.jobs[cid].done():
                        break
                    await asyncio.sleep(.01)
                self.assertIn(cid, links.signins, store.get(cid)["status"])
                url = urlsplit(links.signins[cid][0])
                args = parse_qs(url.query)
                challenge = args["code_challenge"][0]
                self.assertEqual(args["code_challenge_method"],["S256"])
                self.assertTrue(links.callback(cid,"test-code",args["state"][0]))
                await asyncio.wait_for(links.jobs[cid], 5)
                self.assertEqual(store.get(cid)["status"],"Connected")
                self.assertEqual(store.get(cid)["enabled"],[])
                store.enable(cid, ["read_fixture"])
                output, failed = await links.call(cid,"read_fixture",{})
                self.assertFalse(failed)
                self.assertIn("fixture data",output)
                self.assertEqual(calls,["read_fixture"])
                self.assertIn(token, Vault(store,cid).read("oauth"))
                self.assertNotIn(token.encode(), store.path.read_bytes())
