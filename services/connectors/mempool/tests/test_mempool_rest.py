"""Offline wire-contract tests. The opener returns recorded-shape or synthetic bytes."""

from email.message import Message
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mempool_rest as rest


BLOCK = "a" * 64
TX = "b" * 64
ADDRESS = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
API = "http://private.example:3006/api"


class Response(io.BytesIO):
    def __init__(self, body, media="application/json", length=None):
        super().__init__(body)
        self.status = 200
        self.headers = Message()
        self.headers["Content-Type"] = media
        if length is not None:
            self.headers["Content-Length"] = str(length)


class Snapshots(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.backend = SimpleNamespace(api_url=API, source="self_hosted", ensure_mainnet=Mock())
        self.tools = rest.Rest(self.backend)
        opener_patch = patch.object(rest, "build_opener")
        self.builder = opener_patch.start()
        self.addCleanup(opener_patch.stop)
        self.open = self.builder.return_value.open

    async def test_each_get_uses_its_own_wire_contract(self):
        cases = [
            ("get_difficulty_adjustment", (), "/v1/difficulty-adjustment", {"remainingBlocks": 23}),
            ("get_price", (), "/v1/prices", {"USD": 100}),
            ("get_historical_price", ("EUR", "2024-01-01"),
             "/v1/historical-price?currency=EUR&timestamp=1704067200", {"prices": []}),
            ("get_recommended_fees", (), "/v1/fees/recommended", {"fastestFee": 2}),
            ("get_mempool_blocks_fees", (), "/v1/fees/mempool-blocks", [{"medianFee": 3}]),
            ("get_mining_pools", ("1w",), "/v1/mining/pools/1w", {"pools": []}),
            ("get_mining_pool", ("foundryusa",), "/v1/mining/pool/foundryusa", {"id": 1}),
            ("get_mining_blocks_fees", ("3m",), "/v1/mining/blocks/fees/3m", [{"avgFees": 20}]),
            ("get_mempool_info", (), "/mempool", {"count": 10}),
            ("get_mempool_recent", (), "/mempool/recent", [{"txid": TX}]),
            ("get_mempool_txids", (), "/mempool/txids", []),
            ("get_blocks", (), "/v1/blocks", [{"id": BLOCK}]),
            ("get_blocks", (0,), "/v1/blocks/0", [{"id": BLOCK}]),
            ("get_block", (BLOCK,), f"/block/{BLOCK}", {"id": BLOCK}),
            ("get_block_txids", (BLOCK,), f"/block/{BLOCK}/txids", [TX]),
            ("get_block_txs", (BLOCK, 25), f"/block/{BLOCK}/txs/25", [{"txid": TX}]),
            ("get_block_status", (BLOCK,), f"/block/{BLOCK}/status", {"in_best_chain": True}),
            ("get_block_header", (BLOCK,), f"/block/{BLOCK}/header", "ab" * 80),
            ("get_block_txid_by_index", (BLOCK, 1), f"/block/{BLOCK}/txid/1", TX),
            ("get_block_tip_height", (), "/blocks/tip/height", 900000),
            ("get_block_tip_hash", (), "/blocks/tip/hash", BLOCK),
            ("get_block_by_height", (0,), "/block-height/0", BLOCK),
            ("get_address_info", (ADDRESS,), f"/address/{ADDRESS}", {"address": ADDRESS}),
            ("get_address_txs", (ADDRESS,), f"/address/{ADDRESS}/txs", [{"txid": TX}]),
            ("get_address_txs_chain", (ADDRESS,), f"/address/{ADDRESS}/txs/chain", []),
            ("get_address_txs_mempool", (ADDRESS,), f"/address/{ADDRESS}/txs/mempool", []),
            ("get_address_utxo", (ADDRESS,), f"/address/{ADDRESS}/utxo", [{"vout": 0}]),
            ("get_tx_info", (TX,), f"/tx/{TX}", {"txid": TX}),
            ("get_tx_status", (TX,), f"/tx/{TX}/status", {"confirmed": True}),
            ("get_tx_hex", (TX,), f"/tx/{TX}/hex", "0012"),
            ("get_tx_outspend", (TX, 0), f"/tx/{TX}/outspend/0", {"spent": False}),
            ("get_tx_outspends", (TX,), f"/tx/{TX}/outspends", [{"spent": False}]),
            ("get_tx_merkleblock_proof", (TX,), f"/tx/{TX}/merkleblock-proof", "0123abcd"),
        ]
        self.assertEqual({row[0] for row in cases}, {n for n in dir(self.tools) if n.startswith("get_")})
        for name, args, path, value in cases:
            with self.subTest(tool=name, path=path):
                if isinstance(value, (dict, list)):
                    media, body = "application/json", json.dumps(value).encode()
                else:
                    media, body = "text/plain", str(value).encode()
                self.open.return_value = Response(body, media + "; charset=utf-8")
                result = await getattr(self.tools, name)(*args)
                request = self.open.call_args.args[0]
                self.assertEqual((request.get_method(), request.full_url), ("GET", API + path))
                self.assertIsNone(request.data)
                self.assertEqual(request.get_header("Accept"), media)
                self.assertEqual(request.get_header("Authorization"), None)
                self.assertTrue(0 < self.open.call_args.kwargs["timeout"] <= rest.TIMEOUT)
                self.assertEqual(result["source"], "self_hosted")
                self.assertFalse(result["truncated"])
                self.assertEqual(result["data"], value)
        self.assertEqual(self.backend.ensure_mainnet.call_count, len(cases))
        proxy, redirect = self.builder.call_args.args
        self.assertEqual(proxy.proxies, {})
        self.assertIsNone(redirect.redirect_request(None, None, 302, "", {}, "https://example.org"))

    async def test_input_validation_precedes_any_io(self):
        cases = [
            ("get_tx_status", (TX.upper(),)), ("get_block", (BLOCK + "/",)),
            ("get_address_txs", ("../blocks/tip/height",)), ("get_address_info", ("tb1q" + "a"*38,)),
            ("get_block_by_height", (True,)), ("get_tx_outspend", (TX, -1)),
            ("get_block_txs", (BLOCK, 2)), ("get_block_txid_by_index", (BLOCK, 2.3)),
            ("get_blocks", (2**32,)), ("get_mining_pool", ("foo/bar",)),
            ("get_mining_blocks_fees", ("all",)), ("get_mining_pools", ("",)),
            ("get_historical_price", ("BTC", "2024-01-01")),
            ("get_historical_price", ("USD", "2024-02-30")),
            ("get_historical_price", ("USD", "2024-01-01&timestamp=0")),
        ]
        for name, args in cases:
            with self.subTest(tool=name, args=args), self.assertRaises(ValueError):
                await getattr(self.tools, name)(*args)
        self.backend.ensure_mainnet.assert_not_called()
        self.open.assert_not_called()

    async def test_typed_sanitized_errors(self):
        failures = [
            (HTTPError(API, 404, "secret", {}, None), rest.NotFound),
            (HTTPError(API, 401, "secret", {}, None), rest.AccessDenied),
            (HTTPError(API, 403, "secret", {}, None), rest.AccessDenied),
            (HTTPError(API, 429, "secret", {}, None), rest.RateLimited),
            (HTTPError(API, 302, "secret", {}, None), rest.TransportError),
            (HTTPError(API, 500, "secret", {}, None), rest.TransportError),
            (TimeoutError("secret"), rest.ReadTimeout),
            (URLError(TimeoutError("secret")), rest.ReadTimeout),
            (URLError(API), rest.TransportError), (ConnectionResetError(API), rest.TransportError),
        ]
        for failure, expected in failures:
            with self.subTest(failure=type(failure).__name__):
                self.open.side_effect = failure
                with self.assertRaises(expected) as caught:
                    await self.tools.get_recommended_fees()
                self.assertNotIn("private.example", str(caught.exception))
                self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(self.open.call_count, len(failures))

    async def test_mime_shape_encoding_and_hex(self):
        cases = [
            ("get_recommended_fees", (), b"{}", "text/html"),
            ("get_mempool_info", (), b"[]", "application/json"),
            ("get_mempool_recent", (), b'[null]', "application/json"),
            ("get_mempool_txids", (), b'["not-an-id"]', "application/json"),
            ("get_price", (), b'{"USD":NaN}', "application/json"),
            ("get_price", (), b'{"USD":1e9999}', "application/json"),
            ("get_price", (), b"{bad", "application/json"),
            ("get_block_tip_height", (), b"5.2", "text/plain"),
            ("get_block_tip_hash", (), b"n/a", "text/plain"),
            ("get_tx_hex", (TX,), b"123", "text/plain"),
            ("get_tx_hex", (TX,), b"00", "application/json"),
            ("get_tx_hex", (TX,), bytes([255]), "application/octet-stream"),
            ("get_tx_merkleblock_proof", (TX,), b"zzzz", "text/plain"),
            ("get_block_header", (BLOCK,), b"00", "text/plain"),
        ]
        for name, args, body, media in cases:
            self.open.return_value = Response(body, media)
            with self.subTest(tool=name, media=media), self.assertRaises(rest.InvalidResponse):
                await getattr(self.tools, name)(*args)

    async def test_text_requires_explicit_content_type(self):
        reply = Response(BLOCK.encode(), "text/plain")
        del reply.headers["Content-Type"]
        self.open.return_value = reply
        with self.assertRaises(rest.InvalidResponse):
            await self.tools.get_block_tip_hash()

    async def test_size_limits_and_counts(self):
        with patch.object(rest, "MAX_RESPONSE_BYTES", 8):
            for declared in (None, 90):
                self.open.return_value = Response(b"123456789", length=declared)
                with self.assertRaises(rest.ResponseTooLarge):
                    await self.tools.get_mempool_txids()
        self.open.return_value = Response(b"{}", length=20)
        with self.assertRaises(rest.InvalidResponse):
            await self.tools.get_price()
        self.open.return_value = Response(json.dumps([TX] * 55).encode())
        sample = await self.tools.get_mempool_txids()
        self.assertEqual((sample["count"], len(sample["data"])), (55, rest.MAX_TXID_SAMPLE))
        self.assertTrue(sample["truncated"])
        self.open.return_value = Response(b"ab" * 6000, "text/plain")
        tx = await self.tools.get_tx_hex(TX)
        self.assertTrue(tx["truncated"])
        self.assertEqual(tx["hex_chars"], 12000)
        self.assertLess(len(json.dumps(tx)), 5600)

    async def test_nonempty_mempool_never_returns_all_ids(self):
        for count in (0, 1, 2, 8, 9, 17):
            with self.subTest(count=count):
                ids = [format(i, "064x") for i in range(count)]
                self.open.return_value = Response(json.dumps(ids).encode())
                sample = await self.tools.get_mempool_txids()
                self.assertEqual(sample["count"], count)
                self.assertEqual(sample["data"], ids[:min(8, max(0, count - 1))])
                self.assertEqual(sample["truncated"], bool(count))

    async def test_shortened_hex_keeps_whole_bytes(self):
        self.open.return_value = Response(b"aabbcc", "text/plain")
        with patch.object(rest, "compact", return_value=("aab", True)):
            result = await self.tools.get_tx_hex(TX)
        self.assertEqual(result["data"], "aa")
        self.assertTrue(result["truncated"])
        self.assertEqual(result["hex_chars"], 6)

    async def test_fail_closed(self):
        self.backend.ensure_mainnet.side_effect = rest.TransportError("Configured backend unavailable.")
        with self.assertRaises(rest.TransportError):
            await self.tools.get_recommended_fees()
        self.open.assert_not_called()

    async def test_concurrency_cap(self):
        with patch.object(rest, "SLOTS") as slots:
            slots.acquire.return_value = False
            with self.assertRaises(rest.RateLimited):
                await self.tools.get_mempool_info()
            slots.release.assert_not_called()
        self.open.assert_not_called()

    def test_genesis_probe_has_one_fixed_path(self):
        self.open.return_value = Response(BLOCK.encode(), "text/plain")
        self.assertEqual(rest.read_genesis(API), BLOCK)
        self.assertEqual(self.open.call_args.args[0].full_url, API + "/block-height/0")
        self.assertEqual(self.open.call_args.args[0].get_method(), "GET")


if __name__ == "__main__":
    unittest.main()
