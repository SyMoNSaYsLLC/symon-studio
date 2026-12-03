"""Offline coverage for selecting profiles and restricting their tool access."""
from contextlib import asynccontextmanager
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi.testclient import TestClient
from mcp.types import ListToolsResult, Tool, ToolAnnotations

from runtime.config import ALIAS
from runtime.profiles import IMAGE_ID, get_profile
from services.connectors.client import ConnectorError, Connectors
from studio_app.api import create_app
from studio_app.chat import catalog
from studio_app.store import Store


DOLPHIN = "uncensored_symon-1.0"
CODER = "uncensored_symon-coder-1.0"
SIGILS = "symon-sigils-1.0"
SCHEMA = {"name": "read", "description": "Read a number", "inputSchema": {"type": "object"}}
LOCAL = {"base_url": "http://127.0.0.1:8765", "client": ("127.0.0.1", 12345)}


class ApiProfiles(unittest.TestCase):
    def test_long_prompt_admission_depends_on_active_20b_context(self):
        prompt = "語" * 34000
        for context in (4096, 131072):
            with self.subTest(context=context), TemporaryDirectory() as directory:
                store = Store(Path(directory) / "state.sqlite3")
                profile = replace(get_profile(ALIAS), context=context)
                app = create_app(Mock(poll=Mock(return_value=None)), {}, store=store, profile=profile)
                def reply(request):
                    self.assertEqual(json.loads(request.content)["messages"][-1]["content"], prompt)
                    chunk = {"choices": [{"delta": {"content": "read"}, "finish_reason": "stop"}]}
                    return httpx.Response(200, text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n")
                backend = httpx.AsyncClient(transport=httpx.MockTransport(reply))
                with TestClient(app, **LOCAL) as http, patch("studio_app.chat.httpx.AsyncClient", return_value=backend):
                    result = http.post("/api/chat", json={"prompt": prompt})
                    if context == 4096:
                        self.assertEqual(result.status_code, 413)
                    else:
                        self.assertEqual(result.status_code, 200)
                        last = json.loads(result.text.splitlines()[-1])
                        self.assertEqual(last["kind"], "done")
                        self.assertEqual(http.get("/api/chats/" + last["chat"]).json()[0]["prompt"], prompt)
                    too_long = http.post("/api/chat", json={"prompt": "a" * (8193 if context == 4096 else 524289)})
                    self.assertEqual(too_long.status_code, 422)

    def test_recent_turns_preserve_order_and_full_transcript(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "state.sqlite3")
            for i in range(6):
                store.save("a" * 32, str(i), [{"role": "user", "content": str(i)}], [])
            all_turns = store.turns("a" * 32)
            self.assertEqual(len(all_turns), 6)
            self.assertEqual(store.turns("a" * 32, latest=4), all_turns[-4:])

    def test_real_chat_route_carries_alias_to_inference_and_final_event(self):
        for alias in (ALIAS, DOLPHIN, CODER):
            with self.subTest(alias=alias), TemporaryDirectory() as directory:
                store = Store(Path(directory) / "state.sqlite3")
                cid = store.add("https://fixture.invalid/mcp")
                store.discovered(cid, [SCHEMA | {"read_only": True}])
                store.enable(cid, ["read"])
                selected = get_profile(alias)
                app = create_app(Mock(poll=Mock(return_value=None)), {"layers": [1, 1]}, store=store, profile=selected)
                requests = []

                def inference(request):
                    requests.append(json.loads(request.content))
                    chunk = {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}
                    return httpx.Response(200, text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n")

                backend = httpx.AsyncClient(transport=httpx.MockTransport(inference))
                with TestClient(app, **LOCAL) as http, patch("studio_app.chat.httpx.AsyncClient", return_value=backend):
                    self.assertEqual(http.get("/health").json()["model"], alias)
                    self.assertEqual(http.get("/v1/models").json()["data"][0]["id"], alias)
                    self.assertEqual(http.post("/api/chat", json={"model": "wrong", "prompt": "hi"}).status_code, 409)
                    result = http.post("/api/chat", json={"model": alias, "prompt": "hi"})
                    events = [json.loads(line) for line in result.text.splitlines()]
                    self.assertEqual(events[0], {"kind": "text", "text": "ok"})
                    self.assertEqual((events[-1]["kind"], events[-1]["model"]), ("done", alias))
                    self.assertEqual(len(requests), 1)
                    self.assertEqual(requests[0]["model"], alias)
                    if alias == DOLPHIN:
                        self.assertIs(requests[0]["parallel_tool_calls"], False)
                        self.assertEqual(requests[0]["stop"], ["</tool_call>"])
                    else:
                        self.assertNotIn("parallel_tool_calls", requests[0])
                    self.assertEqual(bool(requests[0].get("tools")), selected.tool_policy != "off")
                    self.assertEqual(http.get("/api/chats/" + events[-1]["chat"]).json()[0]["answer"], "ok")

    def test_profile_selector_reports_disabled_reason_without_launching(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "state.sqlite3")
            app = create_app(Mock(poll=Mock(return_value=None)), {}, store=store)
            with TestClient(app, **LOCAL) as http:
                self.assertIn('id="model-profile"', http.get("/").text)
                profiles = http.get("/api/profiles").json()
                self.assertEqual(profiles["active"], ALIAS)
                by_id = {p["id"]: p for p in profiles["profiles"]}
                self.assertTrue({DOLPHIN, CODER, IMAGE_ID, SIGILS} <= by_id.keys())
                self.assertTrue(by_id[SIGILS]["unavailable_reason"])
                self.assertEqual(by_id[CODER]["tool_policy"], "off")
                with patch("studio_app.api.sys.platform", "linux"):
                    container = {p["id"]: p for p in http.get("/api/profiles").json()["profiles"]}
                self.assertIsNone(container[ALIAS]["unavailable_reason"])
                self.assertIn("Windows", container[DOLPHIN]["unavailable_reason"])


class ToolProfiles(unittest.IsolatedAsyncioTestCase):
    def test_older_catalog_and_write_tools_stay_out_of_read_only_profile(self):
        tools = [SCHEMA, SCHEMA | {"name": "write", "read_only": False}, SCHEMA | {"name": "safe", "read_only": True}]
        row = {"id": "fixture", "status": "Connected", "catalog": tools, "enabled": [t["name"] for t in tools]}
        self.assertEqual(len(catalog([row])[0]), 3)
        self.assertEqual(set(catalog([row], "read-only")[1].values()), {("fixture", "safe")})
        self.assertEqual(catalog([row], "off"), ([], {}))

    async def test_read_only_dispatch_rechecks_live_annotation_and_current_permission(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "state.sqlite3")
            cid = store.add("https://fixture.invalid/mcp")
            store.discovered(cid, [SCHEMA | {"read_only": True}])
            store.enable(cid, ["read"])
            client = Connectors(store)
            session = AsyncMock()

            @asynccontextmanager
            async def session_for_row(row):
                yield session

            with patch.object(client, "session", session_for_row):
                for hints in (None, ToolAnnotations(readOnlyHint=False),
                              ToolAnnotations(readOnlyHint=True, destructiveHint=True)):
                    with self.subTest(hints=hints), self.assertRaises(ConnectorError):
                        session.list_tools.return_value = ListToolsResult(tools=[Tool(**SCHEMA, annotations=hints)])
                        await client._call_result(cid, "read", {}, read_only=True)
                    session.call_tool.assert_not_awaited()
                safe = ListToolsResult(tools=[Tool(**SCHEMA, annotations=ToolAnnotations(readOnlyHint=True,
                                                                                        destructiveHint=False))])
                session.list_tools.return_value = safe
                await client._call_result(cid, "read", {}, read_only=True)
                session.call_tool.assert_awaited_once_with("read", {})

                async def revoke(**kwargs):
                    store.enable(cid, [])
                    return safe
                session.list_tools.side_effect = revoke
                with self.assertRaises(ConnectorError):
                    await client._call_result(cid, "read", {}, read_only=True)
                self.assertEqual(session.call_tool.await_count, 1)
