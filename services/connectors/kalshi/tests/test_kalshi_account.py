import base64
import json
import unittest
from contextlib import contextmanager
from unittest.mock import Mock

from cryptography.hazmat.primitives.asymmetric import ed25519

from bridge.kalshi.websocket import sample
from bridge.kalshi.account import get_account
from bridge.kalshi.endpoint_catalog import CATALOG, preview_write
from bridge.kalshi.signing import Credentials


class PrivateApiTest(unittest.TestCase):
    def setUp(self):
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.credentials = Credentials("production", "test-key", self.key)

    def test_full_rest_inventory_and_example(self):
        self.assertEqual(len(CATALOG), 145)
        self.assertEqual(sum(r["signed"] and r["method"] == "GET" for r in CATALOG.values()), 48)
        preview = preview_write("CreateOrderGroup", {}, {"contracts_limit_fp": "10.00"})
        self.assertEqual(preview["status"], "PREVIEW ONLY - NOT SENT")
        self.assertIn("external-api.kalshi.com", preview["url"])
        self.assertIn("201", preview["expected_success"])

    def test_production_signed_get_and_no_write(self):
        fetch = Mock(return_value={"orders": []})
        get_account(self.credentials, "GetOrders", {"limit": 4}, fetch)
        url, headers = fetch.call_args.args
        self.assertEqual(url, "https://external-api.kalshi.com/trade-api/v2/portfolio/orders?limit=4")
        p = (headers["KALSHI-ACCESS-TIMESTAMP"] + "GET/trade-api/v2/portfolio/orders").encode()
        self.key.public_key().verify(base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"]), p)
        with self.assertRaisesRegex(ValueError, "signed GET"):
            get_account(self.credentials, "CreateOrderGroup", {}, fetch)
        fetch.assert_called_once()

    def test_hidden_operations_cannot_be_called_or_prepared(self):
        fetch = Mock()
        with self.assertRaisesRegex(ValueError, "excluded"):
            get_account(self.credentials, "GetEventContractExitTriggers", {"ticker": "ABC"}, fetch)
        with self.assertRaisesRegex(ValueError, "excluded"):
            preview_write("SetEventContractExitTrigger", {"ticker": "ABC"}, {})
        fetch.assert_not_called()

    def test_path_identifier_does_not_change_target(self):
        with self.assertRaisesRegex(ValueError, "path identifier"):
            get_account(self.credentials, "GetOrderGroup", {"order_group_id": "../other"}, Mock())

    def test_production_socket_routes(self):
        for channel, selector, symbol, host, kind in (
                ("cfbenchmarks_value_5hz", "index_ids", "BRTI", "external-api-ws.kalshi.com", "cfbenchmarks_value_5hz"),
                ("pyth_value", "underlying_tickers", "Metal.XAU/USD", "external-api-ws.kalshi.com", "pyth_value"),
                ("fill", None, None, "user-ws.kalshi.com", "fill")):
            with self.subTest(channel=channel):
                ws = Mock()
                ws.recv.side_effect = [json.dumps({"type": kind, "msg": {"fixture": True}}), TimeoutError()]
                @contextmanager
                def connect(url, **kwargs):
                    self.assertEqual(url, "wss://" + host + "/trade-api/ws/v2")
                    self.assertIn("KALSHI-ACCESS-SIGNATURE", kwargs["additional_headers"])
                    yield ws
                result = sample(self.credentials, channel, [symbol] if selector else None, connect=connect)
                params = json.loads(ws.send.call_args.args[0])["params"]
                self.assertEqual(params, {"channels": [channel], **({selector: [symbol]} if selector else {})})
                self.assertEqual(len(result["messages"]), 1)
