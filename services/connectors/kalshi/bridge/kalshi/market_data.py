"""Read live data from fixed public Kalshi GET routes."""
import json
import re
from itertools import islice
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE_URL = "https://external-api.kalshi.com/trade-api/v2"
TICKER_PATTERN = r"[A-Z0-9_-]{1,128}"
FIELDS = ("ticker", "event_ticker", "title", "status", "close_time", "yes_bid_dollars",
          "yes_ask_dollars", "no_bid_dollars", "no_ask_dollars", "rules_primary")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


MAX_RESPONSE_BYTES = 1024**2
MAX_SERIES_BYTES = 4 * MAX_RESPONSE_BYTES


class BoundedStream:
    def __init__(self, stream, limit):
        self.stream = stream
        self.remaining = limit

    def read(self, size):
        data = self.stream.read(min(size, self.remaining + 1))
        self.remaining -= len(data)
        if self.remaining < 0:
            raise ValueError("Series sample exceeded the size limit; try a smaller limit or a category")
        return data


def series_sample(stream, limit):
    import ijson

    try:
        events = ijson.parse(BoundedStream(stream, MAX_SERIES_BYTES), use_float=True)
        for prefix, event, _ in events:
            if prefix == "series":
                if event == "null":
                    return {"series": []}
                if event == "start_array":
                    return {"series": list(islice(ijson.items(events, "series.item"), limit + 1))}
                break
    except (ijson.JSONError, OverflowError, UnicodeError):
        raise ValueError("Provider returned invalid series JSON") from None
    raise ValueError("Unexpected series list response")


def get_json(url, headers, *, series_limit=None):
    req = Request(url, method="GET", headers={"Accept": "application/json", **headers})
    try:
        with build_opener(NoRedirect()).open(req, timeout=8) as rsp:
            if series_limit is not None:
                return series_sample(rsp, series_limit)
            raw = rsp.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        status = exc.code
        exc.close()
        hint = ("; check access and entitlements" if status in (401, 403)
                else "; wait and retry" if status == 429 else "")
        raise ValueError(f"Upstream HTTP {status}{hint}") from None
    except (URLError, OSError):
        raise ValueError("Data provider was unreachable or timed out") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Provider response exceeded the size limit")
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError("Provider returned invalid JSON") from None
    if not isinstance(result, dict):
        raise ValueError("Unexpected provider response shape")
    return result


def ticker(value):
    if not isinstance(value, str) or not re.fullmatch(TICKER_PATTERN, value):
        raise ValueError("Enter an uppercase Kalshi ticker, not a URL")
    return value


def summarize(row):
    if not isinstance(row, dict):
        raise ValueError("Unexpected Kalshi market data")
    return {key: row[key] for key in FIELDS if key in row}


class Reader:
    def __init__(self, *, fetch=get_json):
        self.fetch = fetch

    def list_markets(self, limit=5, series_ticker=None):
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("limit must be an integer from 1 through 10")
        query = {"limit": limit, "status": "open"}
        if series_ticker is not None:
            query["series_ticker"] = ticker(series_ticker)
        result = self.fetch(BASE_URL + "/markets?" + urlencode(query), {})
        rows = result.get("markets")
        if not isinstance(rows, list):
            raise ValueError("Unexpected Kalshi market list")
        return {"source": "Kalshi market-data REST", "markets": [summarize(row) for row in rows[:limit]],
                "has_more": bool(result.get("cursor"))}

    def list_perps(self, limit):
        """Return a bounded sample from Kalshi's unpaginated Perps markets list."""
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("limit must be an integer from 1 through 10")
        result = self.fetch(BASE_URL + "/margin/markets", {})
        markets = result.get("markets")
        if not isinstance(markets, list):
            raise ValueError("Unexpected Kalshi Perps market list")
        return {**result, "markets": markets[:limit], "truncated": len(markets) > limit}

    def get_market(self, ticker):
        if not isinstance(ticker, str) or not re.fullmatch(TICKER_PATTERN, ticker):
            raise ValueError("Enter an uppercase Kalshi ticker, not a URL")
        result = self.fetch(BASE_URL + "/markets/" + ticker, {})
        return {"source": "Kalshi market-data REST", "market": summarize(result.get("market"))}
