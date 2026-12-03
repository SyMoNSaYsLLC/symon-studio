import asyncio
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import Backend, BackendPolicyError, GENESIS, PUBLIC_API, compact, validate_address
from mempool_rest import Rest, TransportError
from server import create_server


def self_host(base):
    return Backend.from_env({"SYMON_MEMPOOL_BACKEND": "self_hosted", "SYMON_MEMPOOL_BASE_URL": base})


class BackendPolicyTests(unittest.TestCase):
    def test_explicit_selection(self):
        for config in ({}, {"SYMON_MEMPOOL_BACKEND": "self_hosted"}, {"SYMON_MEMPOOL_BACKEND": "auto"},
                       {"SYMON_MEMPOOL_BASE_URL": PUBLIC_API},
                       {"SYMON_MEMPOOL_BACKEND": "public", "SYMON_MEMPOOL_BASE_URL": "http://node/api"}):
            with self.subTest(config=config), self.assertRaises(BackendPolicyError):
                Backend.from_env(config)
        public = Backend.from_env({"SYMON_MEMPOOL_BACKEND": "public"})
        self.assertEqual(public.api_url, PUBLIC_API)
        self.assertEqual(public.ws_url, "wss://mempool.space/api/v1/ws")

    def test_server_refuses_to_start_unconfigured(self):
        import os
        env = {k: v for k, v in os.environ.items() if not k.startswith("SYMON_MEMPOOL_")}
        for script in ("server.py", "http_server.py"):
            result = subprocess.run([sys.executable, "-B", str(ROOT / script)], env=env,
                                    capture_output=True, stdin=subprocess.DEVNULL, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Set SYMON_MEMPOOL_BACKEND", result.stderr)

    def test_same_origin_and_mount(self):
        for base, ws in (
            ("http://umbrel.local:3006/api", "ws://umbrel.local:3006/api/v1/ws"),
            ("http://[::1]:3006/api/", "ws://[::1]:3006/api/v1/ws"),
            ("https://mynode.local/bitcoin/api", "wss://mynode.local/bitcoin/api/v1/ws"),
        ):
            with self.subTest(base=base):
                backend = self_host(base)
                self.assertEqual(backend.api_url, base.rstrip("/"))
                self.assertEqual(backend.ws_url, ws)
                self.assertEqual(backend.source, "self_hosted")

    def test_ambiguous_or_credentialed_urls_refused(self):
        for base in ("file:///tmp/api", "ws://node/api", "http:///api", "http://user@node/api",
                     "http://a:b@node/api", "http://node:0/api", "http://node:65536/api",
                     "http://node:/api", "http://[::1]other/api", "http://node/api?",
                     "http://node/api#", "http://node/api?key=x", "http://node/api#x",
                     "http://node/x/../api", " http://node/api", "http://node/\napi",
                     "http://node\\other/api", "http://node/%2f/api", "http://node/"):
            with self.subTest(base=base), self.assertRaises(BackendPolicyError):
                self_host(base)

    def test_mainnet_required_before_reads_and_cached_only_on_success(self):
        node = self_host("http://umbrel.local:3006/api")
        with patch("mempool_rest.read_genesis", side_effect=["0" * 64, GENESIS]) as genesis:
            with self.assertRaisesRegex(BackendPolicyError, "mainnet"):
                node.ensure_mainnet()
            node.ensure_mainnet()
            node.ensure_mainnet()
            self.assertEqual(genesis.call_count, 2)
            genesis.assert_called_with(node.api_url)

    def test_offline_unreachable_never_tries_public_or_snapshot(self):
        node = self_host("http://node.local:3006/api")
        with patch("mempool_rest._read_url", side_effect=TransportError("Backend unavailable")) as read:
            with self.assertRaises(TransportError):
                asyncio.run(Rest(node).get_block_tip_height())
            self.assertEqual(read.call_count, 1)
            self.assertEqual(read.call_args.args[:2], (node.api_url, "/block-height/0"))

    def test_api_schema_limits_and_rejects_extra_parameters(self):
        mcp = create_server(Backend.from_env({"SYMON_MEMPOOL_BACKEND": "public"}))
        allowed = {"currency", "date", "time_period", "slug", "start_height", "block_hash",
                   "start_index", "index", "height", "address", "txid", "vout",
                   "stream", "symbol", "limit", "seconds"}
        for tool in asyncio.run(mcp.list_tools()):
            with self.subTest(tool=tool.name):
                self.assertLessEqual(set(tool.inputSchema["properties"]), allowed)
                self.assertIs(tool.inputSchema["additionalProperties"], False)
        with patch("mempool_rest._read_url") as request:
            with self.assertRaisesRegex(Exception, "Extra inputs"):
                asyncio.run(mcp.call_tool("get_recommended_fees", {"host": "untrusted.invalid"}))
            request.assert_not_called()

    def test_address_syntax_mainnet_only(self):
        for value in ("tb1q" + "q" * 38, "bc1" + "Qq" * 16, "BC1Q" + "Q" * 37 + "\u212a", "../", "1" + "O" * 26):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_address(value)
        self.assertEqual(validate_address("BC1Q" + "Q" * 38), "bc1q" + "q" * 38)

    def test_compaction_preserves_complete_identifiers(self):
        value = [{"txid": "b" * 64, "script": "f" * 96} for _ in range(25)]
        result, clipped = compact(value, 850)
        self.assertTrue(clipped)
        for row in result:
            if "txid" in row:
                self.assertEqual(row["txid"], "b" * 64)

    def test_nested_values_respect_studio_budget(self):
        original = {"rows": [{"id": n, "data": '\n"' * 9000} for n in range(100)], "count": 100}
        result, clipped = compact(original)
        self.assertTrue(clipped)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), 4200)
        self.assertEqual(result["count"], 100)
        value = {"height": 42, "fees": [1, 2]}
        self.assertEqual(compact(value), (value, False))


if __name__ == "__main__":
    unittest.main()
