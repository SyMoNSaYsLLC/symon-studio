import asyncio
from http import HTTPStatus
import json
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.exceptions import InvalidStatus
from websockets.http11 import Response

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mempool_ws as ws


class Socket:
    """A quiet stream waits for the client's deadline after its scripted frames."""

    def __init__(self, *frames):
        self.frames = iter(frames)
        self.requests = []
        self.closed = False
        self.reads = 0
        self.subscribed = asyncio.Event()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.closed = True

    async def send(self, raw):
        self.requests.append(json.loads(raw))
        self.subscribed.set()

    async def recv(self):
        self.reads += 1
        raw = next(self.frames, None)
        if raw is None:
            await asyncio.Future()
        return raw


class SampleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.backend = Mock(ws_url="ws://private.invalid/api/v1/ws", source="self_hosted")
        self.api = ws.Streams(self.backend)

    async def test_exact_subscriptions_and_selected_fields(self):
        address = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
        txid = "ba" * 32
        cases = [
            ("blocks", None, {"action": "want", "data": ["blocks"]}, {"block": {"height": 900000}}),
            ("stats", None, {"action": "want", "data": ["stats"]}, {"fees": {"fastestFee": 2}}),
            ("mempool-blocks", None, {"action": "want", "data": ["mempool-blocks"]},
             {"mempool-blocks": [{"nTx": 2}]}),
            ("track-address", address, {"track-address": address}, {"address-transactions": []}),
            ("track-tx", txid, {"track-tx": txid}, {"txPosition": {"txid": txid}}),
            ("track-mempool-txids", None, {"track-mempool-txids": True}, {"mempool-txids": {"added": [txid]}}),
            ("track-rbf", None, {"track-rbf": "all"}, {"rbfLatest": []}),
        ]
        for stream, symbol, request, selected in cases:
            with self.subTest(stream=stream):
                socket = Socket('{"init":true}', json.dumps({**selected, "unrelated": "ignored"}))
                with patch.object(ws, "_FixedConnection", return_value=socket) as connect:
                    result = await self.api.sample_stream(stream, symbol, limit=1)
                self.assertEqual(socket.requests, [request])
                self.assertTrue(socket.closed)
                connect.assert_called_once()
                self.assertEqual(connect.call_args.args, (self.backend.ws_url,))
                self.assertIsNone(connect.call_args.kwargs["proxy"])
                self.assertEqual(connect.call_args.kwargs["max_size"], ws.MAX_MESSAGE_BYTES)
                self.assertEqual(result, {"source": "self_hosted", "stream": stream,
                                          "frames": [selected], "continuous": False, "truncated": True})

    async def test_limits_and_stream_validation_precede_network(self):
        invalid = [
            {"stream": "lightning"}, {"stream": "track-tx", "symbol": "aa/../tx"},
            {"stream": "track-tx", "symbol": "AA" * 32}, {"stream": "track-address"},
            {"stream": "track-address", "symbol": "tb1" + "a" * 32},
            {"stream": "blocks", "symbol": ""}, {"stream": "stats", "seconds": 6},
            {"stream": "stats", "seconds": True}, {"stream": "stats", "limit": 0},
            {"stream": "stats", "limit": 5}, {"stream": "stats", "limit": 1.0},
        ]
        with patch.object(ws, "_FixedConnection") as connect:
            for kwargs in invalid:
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    await self.api.sample_stream(**kwargs)
        connect.assert_not_called()
        self.backend.ensure_mainnet.assert_not_called()

    async def test_quiet_stream_closes_at_deadline(self):
        socket = Socket('{"unrelated":true}')
        with patch.object(ws, "_FixedConnection", return_value=socket):
            result = await asyncio.wait_for(self.api.sample_stream("stats", seconds=1), timeout=3)
        self.assertEqual(result["frames"], [])
        self.assertFalse(result["truncated"])
        self.assertTrue(socket.closed)

    async def test_unrelated_message_count_reaches_cap(self):
        socket = Socket(*(['{"hello":true}'] * (ws.MAX_MESSAGES + 1)))
        with patch.object(ws, "_FixedConnection", return_value=socket):
            result = await self.api.sample_stream("stats")
        self.assertTrue(result["truncated"])
        self.assertEqual(socket.reads, ws.MAX_MESSAGES)
        self.assertTrue(socket.closed)

    async def test_large_messages_return_bounded_frame_data(self):
        txids = [f"{number:064x}" for number in range(8000)]
        raw = json.dumps({"mempool-txids": {"added": txids}})
        socket = Socket(*([raw] * 5))
        with patch.object(ws, "_FixedConnection", return_value=socket):
            result = await self.api.sample_stream("track-mempool-txids", limit=4)
        self.assertLess(len(json.dumps(result)), 4000)
        self.assertEqual(len(result["frames"]), 4)
        self.assertEqual(socket.reads, 4)
        self.assertTrue(result["truncated"])
        self.assertTrue(socket.closed)

    async def test_invalid_frames_and_server_errors_close_without_echo(self):
        for raw in (b"data", "{", "[]", '{"fees":{"minimumFee":1e999}}', '{"error":"private.invalid/path"}'):
            with self.subTest(raw=raw):
                socket = Socket(raw)
                with patch.object(ws, "_FixedConnection", return_value=socket):
                    with self.assertRaises(ws.StreamError) as raised:
                        await self.api.sample_stream("stats")
                self.assertNotIn("private.invalid", str(raised.exception))
                self.assertTrue(socket.closed)

    async def test_self_hosted_identity_error_never_opens_a_socket(self):
        self.backend.ensure_mainnet.side_effect = ValueError("Bitcoin mainnet identity failed.")
        with patch.object(ws, "_FixedConnection") as connect:
            with self.assertRaisesRegex(ValueError, "identity failed"):
                await self.api.sample_stream("stats")
        connect.assert_not_called()

    async def test_stalled_self_hosted_identity_check_obeys_deadline(self):
        release_check = Event()
        self.backend.ensure_mainnet.side_effect = release_check.wait
        try:
            with patch.object(ws, "IDENTITY_TIMEOUT", 0.05), patch.object(ws, "_FixedConnection") as connect:
                with self.assertRaisesRegex(ws.StreamError, "Timeout"):
                    await asyncio.wait_for(self.api.sample_stream("stats"), timeout=2)
                connect.assert_not_called()
        finally:
            release_check.set()

    async def test_handshake_status_and_timeout_are_sanitized(self):
        for status, message in ((401, "Access denied"), (403, "Access denied"),
                                (404, "Not found"), (429, "Rate limited")):
            failure = InvalidStatus(Response(status, "private.invalid", Headers(), b"sensitive"))
            with self.subTest(status=status), patch.object(ws, "_FixedConnection", side_effect=failure):
                with self.assertRaisesRegex(ws.StreamError, message) as error:
                    await self.api.sample_stream("stats")
                self.assertNotIn("private.invalid", str(error.exception))
                self.assertNotIn("sensitive", str(error.exception))
        with patch.object(ws, "_FixedConnection", side_effect=TimeoutError("private.invalid")):
            with self.assertRaisesRegex(ws.StreamError, "Timeout"):
                await self.api.sample_stream("stats")

    async def test_client_aborts_oversized_wire_message(self):
        async def scripted(socket):
            await socket.recv()
            await socket.send("x" * (ws.MAX_MESSAGE_BYTES + 1))
            await socket.wait_closed()

        async with serve(scripted, "127.0.0.1", 0) as origin:
            self.backend.ws_url = f"ws://127.0.0.1:{origin.sockets[0].getsockname()[1]}/api/v1/ws"
            with self.assertRaisesRegex(ws.StreamError, "Size limit"):
                await self.api.sample_stream("stats")

    async def test_concurrency_cap_across_clients_and_release_on_cancel(self):
        first, second = Socket(), Socket()
        with patch.object(ws, "_FixedConnection", side_effect=[first, second]):
            calls = [asyncio.create_task(ws.Streams(self.backend).sample_stream("stats")) for _ in range(2)]
            try:
                await asyncio.wait_for(asyncio.gather(first.subscribed.wait(), second.subscribed.wait()), 2)
                with self.assertRaisesRegex(ws.StreamError, "Busy"):
                    await self.api.sample_stream("blocks")
            finally:
                for call in calls:
                    call.cancel()
                await asyncio.gather(*calls, return_exceptions=True)
        self.assertTrue(first.closed and second.closed)
        with patch.object(ws, "_FixedConnection", return_value=Socket('{"fees":{}}')):
            await self.api.sample_stream("stats", limit=1)

    async def test_handshake_redirect_does_not_contact_secondary_server(self):
        requests = []

        async def target(socket):
            requests.append("unexpected target connection")

        async with serve(target, "127.0.0.1", 0) as other:
            port = other.sockets[0].getsockname()[1]

            def redirect(connection, request):
                requests.append(request.path)
                response = connection.respond(HTTPStatus.TEMPORARY_REDIRECT, "")
                response.headers["Location"] = f"ws://127.0.0.1:{port}/unexpected"
                return response

            async with serve(target, "127.0.0.1", 0, process_request=redirect) as origin:
                self.backend.ws_url = f"ws://127.0.0.1:{origin.sockets[0].getsockname()[1]}/api/v1/ws"
                with self.assertRaisesRegex(ws.StreamError, "handshake rejected"):
                    await self.api.sample_stream("stats")
        self.assertEqual(requests, ["/api/v1/ws"])
