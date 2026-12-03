"""Exercise a real stdio child through the same client and permissions used by Studio chat."""
import json
from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from mcp.types import ListToolsResult, Tool, ToolAnnotations

from services.connectors.client import SOURCE_PROVIDERS, ConnectorError, Connectors, endpoint
from services.connectors.stdio import PREFIX, programs
from studio_app.store import Store


class Sources(unittest.IsolatedAsyncioTestCase):
    async def test_cloud_presets_filter_discovery_and_recheck_even_for_default_model(self):
        schema = {"type": "object"}
        read = Tool(name="read", inputSchema=schema, annotations=ToolAnnotations(readOnlyHint=True))
        write = Tool(name="write", inputSchema=schema, annotations=ToolAnnotations(readOnlyHint=False))
        session = AsyncMock()

        @asynccontextmanager
        async def connect(*args, **kwargs):
            yield session

        with TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "test.sqlite3")
            host = Connectors(store)
            with patch.object(host, "session", connect):
                for url in SOURCE_PROVIDERS:
                    cid = store.add(url)
                    session.list_tools.return_value = ListToolsResult(tools=[read, write])
                    await host.discover(cid)
                    self.assertEqual([t["name"] for t in store.get(cid)["catalog"]], ["read"])
                    store.enable(cid, ["read"])
                    session.list_tools.return_value = ListToolsResult(tools=[write])
                    with self.assertRaises(ConnectorError):
                        await host._call_result(cid, "read", {})
                session.call_tool.assert_not_awaited()

    async def test_real_discovery_and_permissioned_source_read(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, SYMON_STDIO_CONFIG=""):
            programs.cache_clear()
            self.addCleanup(programs.cache_clear)
            store = Store(Path(temp) / "test.sqlite3")
            host = Connectors(store)
            cid = store.add(endpoint(PREFIX + "sources"))
            await host.discover(cid)
            row = store.get(cid)
            self.assertEqual(row["status"], "Connected", row["status"])
            self.assertEqual(row["enabled"], [])
            self.assertEqual({x["name"] for x in row["catalog"]},
                             {"workspace_status", "list_approved_files", "read_approved_file"})
            self.assertTrue(all(x["read_only"] for x in row["catalog"]))
            with self.assertRaises(ConnectorError):
                await host.call(cid, "read_approved_file", {"path": "SOURCE-REVIEW.md"}, read_only=True)
            store.enable(cid, ["read_approved_file"])
            result, failed = await host.call(cid, "read_approved_file",
                                            {"path": "SOURCE-REVIEW.md", "line_count": 6}, read_only=True)
            self.assertFalse(failed)
            self.assertIn("Studio", result)
            _, failed = await host.call(cid, "read_approved_file", {"path": "LICENSE"}, read_only=True)
            self.assertTrue(failed)

    def test_registry_is_operator_selected_and_program_is_not_a_url(self):
        with TemporaryDirectory() as temp:
            file = Path(temp) / "mcp.json"
            file.write_text(json.dumps({"mcpServers": {"example": {"command": sys.executable, "args": ["-I"]}}}))
            with patch.dict(os.environ, SYMON_STDIO_CONFIG=str(file)):
                programs.cache_clear()
                self.addCleanup(programs.cache_clear)
                url = PREFIX + "example"
                self.assertEqual(endpoint(url), url)
                self.assertEqual(programs()[url].command, sys.executable)
                for invalid in (url + "?args=x", url + "/../sources", PREFIX + "unregistered"):
                    with self.assertRaises(ValueError):
                        endpoint(invalid)
                file.write_text('{"mcpServers":{"example":{"command":"unregistered.exe"}}}')
                programs.cache_clear()
                with self.assertRaisesRegex(ValueError, "absolute path"):
                    programs()
