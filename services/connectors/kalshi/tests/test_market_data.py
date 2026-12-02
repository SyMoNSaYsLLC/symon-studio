"""Regression tests for bounded downloads of unpaginated market data."""
import io
import unittest
from unittest.mock import patch

from bridge.kalshi.market_data import BASE_URL, MAX_RESPONSE_BYTES, Reader, get_json
from bridge.kalshi.prediction_routes import call_prediction


class MarketDataTest(unittest.TestCase):
    def test_series_stops_before_downloading_the_full_catalog(self):
        raw = b'{"series":[{"ticker":"A"},{"ticker":"B"},{"padding":"' + b"x" * (8 * 1024**2) + b'"}]}'
        stream = io.BytesIO(raw)
        with patch("bridge.kalshi.market_data.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value = stream
            result = get_json(BASE_URL + "/series", {}, series_limit=1)
            self.assertEqual(result["series"], [{"ticker": "A"}, {"ticker": "B"}])
            self.assertLess(stream.tell(), MAX_RESPONSE_BYTES)

    def test_series_still_has_a_hard_download_limit(self):
        raw = b'{"series":[{"padding":"' + b"x" * (5 * 1024**2) + b'"}]}'
        with patch("bridge.kalshi.market_data.build_opener") as opener:
            opener.return_value.open.side_effect = lambda *a, **kw: io.BytesIO(raw)
            with self.assertRaisesRegex(ValueError, "size limit"):
                get_json(BASE_URL + "/series", {}, series_limit=1)
            with self.assertRaisesRegex(ValueError, "size limit"):
                get_json(BASE_URL + "/markets", {})

    def test_null_series_is_empty(self):
        with patch("bridge.kalshi.market_data.build_opener") as opener:
            opener.return_value.open.side_effect = lambda *a, **kw: io.BytesIO(b'{"series":null}')
            row = call_prediction(Reader(), "list_series", {"category": "No Match"})
            self.assertEqual(row["data"], {"series": [], "truncated": False})
