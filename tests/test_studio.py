import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from services.connectors.client import (
    BLOCKCHAIN_LOCAL_MCP, LOCAL_NO_AUTH_MCP, ConnectorError, Connectors, Vault, endpoint,
)
from runtime import download
from runtime.config import BRANDED_MODEL_NAME, BRANDED_MODEL_SHA, MODEL_NAME, MODEL_SHA
from runtime.gpu import Evidence, GPU
from studio_app.api import create_app
from studio_app.chat import catalog, generate
from studio_app.store import Store


class ModelDownloadTests(unittest.TestCase):
    def test_existing_models_use_their_launch_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            for name, digest in ((BRANDED_MODEL_NAME.upper(), BRANDED_MODEL_SHA), (MODEL_NAME, MODEL_SHA)):
                with self.subTest(name=name):
                    model = Path(directory) / name
                    model.touch()
                    with (
                        patch.object(download, "model_path", return_value=model),
                        patch.object(download, "verify") as verify,
                        patch.object(download, "fetch_range") as fetch_range,
                    ):
                        download.model()
                    verify.assert_called_once_with(model, digest)
                    fetch_range.assert_not_called()


class LocalContracts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "test.sqlite3")
        self.cid = self.store.add("https://example.invalid/mcp")
        self.schema = {"name": "lookup", "description": "Fixture only",
                       "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}}
        self.store.discovered(self.cid, [self.schema])

    def test_https_and_no_url_credentials(self):
        for value in ("http://a/mcp", "https://user:secret@a/mcp", "https://a/mcp?token=value"):
            with self.assertRaises(ValueError):
                endpoint(value)

    def test_blockchain_requires_exact_local_endpoint(self):
        url = "http://127.0.0.1:8768/mcp"
        self.assertEqual(BLOCKCHAIN_LOCAL_MCP, url)
        self.assertIn(url, LOCAL_NO_AUTH_MCP)
        self.assertEqual(endpoint(url), url)
        for other in (url + "/", url + "?token=x", url + "#fragment", url.replace("8768", "8769"),
                      url.replace("127.0.0.1", "localhost"), url.replace("127.0.0.1", "user@127.0.0.1")):
            with self.subTest(other=other), self.assertRaises(ValueError):
                endpoint(other)

    async def test_blockchain_preset_rejects_credentials_and_adds_by_url(self):
        app = create_app(None, None, store=self.store)
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 12345))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as http:
            page = await http.get("/")
            self.assertIn(f'data-mcp-preset="{BLOCKCHAIN_LOCAL_MCP}"', page.text)
            with patch.object(Connectors, "start") as discover:
                denied = await http.post("/api/connectors", json={"url": BLOCKCHAIN_LOCAL_MCP, "token": "fixture"})
                self.assertEqual(denied.status_code, 422)
                discover.assert_not_called()
                added = await http.post("/api/connectors", json={"url": BLOCKCHAIN_LOCAL_MCP})
                self.assertEqual(added.status_code, 200)
                cid = added.json()["id"]
                discover.assert_called_once_with(cid)
                self.assertEqual(self.store.get(cid)["enabled"], [])

    def test_discovery_is_opt_in(self):
        self.assertEqual(catalog(self.store.connectors()), ([], {}))
        with self.assertRaises(ValueError):
            self.store.enable(self.cid, ["unknown"])
        self.store.enable(self.cid, ["lookup"])
        tools, names = catalog(self.store.connectors())
        self.assertEqual(tools[0]["function"]["parameters"], self.schema["inputSchema"])
        self.assertEqual(list(names.values()), [(self.cid, "lookup")])
        self.store.discovered(self.cid, [])
        self.assertEqual(catalog(self.store.connectors()), ([], {}))

    def test_gpu_evidence(self):
        ev = Evidence("CUDA0", GPU)
        ev.observe(f"using device CUDA0 ({GPU})")
        ev.observe("offloaded 4/25 layers to GPU")
        self.assertEqual(ev.snapshot(), (True, (4,25)))
        self.assertEqual(set(ev.missing_cuda_buffers()), {"kv","compute","model"})
        ev.observe("llama_kv_cache: CUDA0 KV buffer size = 3072.00 MiB")
        ev.observe("llama_kv_cache: CUDA0 KV buffer size = 18.00 MiB")
        ev.observe("llama_kv_cache: CPU KV buffer size = 40.00 MiB")
        self.assertEqual(ev.cuda_buffers["kv"], 3090.0)
        self.assertEqual(ev.kv_banks_mib, [3072.0, 18.0])
        self.assertEqual(ev.cpu_kv_mib, 40.0)

    def test_credential_is_dpapi_protected(self):
        vault = Vault(self.store, self.cid)
        value = "offline-fixture-token-123"
        vault.write("bearer", value)
        self.assertEqual(vault.read("bearer"), value)
        self.assertNotIn(value.encode(), self.store.path.read_bytes())
        self.assertNotIn(value, str(self.store.connectors()))

    def test_oauth_callback_bound_to_attempt(self):
        links = Connectors(self.store)
        async def exchange():
            future = asyncio.get_running_loop().create_future()
            links.signins[self.cid] = ("https://example.invalid/authorize", "expected", future)
            self.assertFalse(links.callback(self.cid, "code", "wrong"))
            self.assertTrue(links.callback(self.cid, "code", "expected"))
            self.assertEqual(await future, ("code", "expected"))
            self.assertFalse(links.callback(self.cid, "replay", "expected"))
        asyncio.run(exchange())

    async def test_revoked_before_dispatch(self):
        self.store.enable(self.cid, ["lookup"])
        client = Connectors(self.store)
        session = AsyncMock()
        @asynccontextmanager
        async def handshake(row):
            self.store.enable(self.cid, [])
            yield session
        with patch.object(client, "session", handshake), self.assertRaises(ConnectorError):
            await client.call(self.cid, "lookup", {})
        session.call_tool.assert_not_awaited()

    async def test_fragmented_tool_calls_are_returned_to_model(self):
        self.store.enable(self.cid, ["lookup"])
        client = AsyncMock()
        client.call.return_value = ("fixture-result", False)
        async def inference(http, messages, tools, model, *, model_api, context):
            if messages[-1]["role"] == "tool":
                self.assertEqual(messages[-1]["tool_call_id"], "call-1")
                self.assertEqual(messages[-1]["content"], "fixture-result")
                yield {"content": "Fixture answer."}
            else:
                name = tools[0]["function"]["name"]
                yield {"tool_calls":[{"index":0,"id":"call-1","function":{"name":name,"arguments":'{"query"'}}]}
                yield {"tool_calls":[{"index":0,"function":{"arguments":':"example"}'}}]}
        with patch("studio_app.chat.deltas", inference):
            events = [e async for e in generate("a"*32, "Fixture question", self.store, client)]
        client.call.assert_awaited_once_with(self.cid, "lookup", {"query":"example"}, read_only=False)
        self.assertEqual([e.get("status") for e in events if e["kind"] == "tool"], ["Calling","Completed"])
        self.assertEqual(events[-1]["kind"], "done")
        self.assertEqual(self.store.turns("a"*32)[0][0][-1]["content"], "Fixture answer.")
