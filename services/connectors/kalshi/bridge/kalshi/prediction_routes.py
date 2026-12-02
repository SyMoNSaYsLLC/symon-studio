"""Allowlisted GET tools for Kalshi Predictions (separate from perps)."""
import re
from urllib.parse import urlencode

from bridge.kalshi.market_data import BASE_URL
from bridge.kalshi.endpoint_catalog import CATALOG
from bridge.kalshi.market_routes import CSV_PARAMS, PUBLIC_ROUTES
TICKER = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", "maxLength": 200}
TICKERS = {"type": "array", "items": TICKER, "minItems": 1, "maxItems": 10, "uniqueItems": True}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 100, "default": 100}
SERIES_LIMIT = {**LIMIT, "default": 25}
CURSOR = {"type": "string", "maxLength": 2048, "description": "Cursor from the previous page."}
TEXT = {"type": "string", "minLength": 1, "maxLength": 128}
BOOL = {"type": "boolean"}
TS = {"type": "integer", "minimum": 0, "maximum": 9_999_999_999, "description": "Unix seconds, not milliseconds."}
CANDLES = {
    "start_ts": TS, "end_ts": TS,
    "period_interval": {"type": "integer", "enum": [1, 60, 1440], "description": "Interval in minutes."},
    "include_latest_before_start": BOOL,
}
CANDLE_REQUIRED = ("start_ts", "end_ts", "period_interval")

# name: (description, relative path, optional/required arguments, defaults)
ROUTES = {
    "get_exchange_status": ("Read Kalshi Predictions exchange availability.", "/exchange/status", {}, (), {}),
    "get_exchange_schedule": ("Read Kalshi Predictions exchange hours.", "/exchange/schedule", {}, (), {}),
    "get_user_data_timestamp": ("Read the exchange's data freshness timestamp, not account records.",
                                "/exchange/user_data_timestamp", {}, (), {}),
    "get_series_fee_changes": ("Read scheduled series fee changes.", "/series/fee_changes",
                               {"series_ticker": TICKER, "show_historical": BOOL}, (), {}),
    "get_series": ("Read one series' metadata.", "/series/{series_ticker}",
                   {"series_ticker": TICKER, "include_volume": BOOL}, ("series_ticker",), {}),
    "list_series": ("Browse series by exact category or tags. Returns a bounded sample, not a paginated catalog.",
                    "/series", {"category": TEXT, "tags": TEXT, "limit": SERIES_LIMIT, "include_product_metadata": BOOL,
                                "include_volume": BOOL, "min_updated_ts": TS}, (), {"limit": 25}),
    "get_market": ("Read one Predictions market's metadata.", "/markets/{ticker}",
                   {"ticker": TICKER}, ("ticker",), {}),
    "list_markets": ("Read one page of Predictions markets. Pass the returned cursor to get the next page.",
                     "/markets", {"limit": LIMIT, "cursor": CURSOR, "series_ticker": TICKER, "event_ticker": TICKER,
                                  "status": {"type": "string", "enum": ["unopened", "open", "paused", "closed", "settled"]},
                                  "tickers": TICKERS, "mve_filter": {"type": "string", "enum": ["only", "exclude"]},
                                  **{f"{end}_{field}_ts": TS for end in ("min", "max")
                                     for field in ("created", "updated", "close", "settled")}},
                     (), {"limit": 100}),
    "get_trades": ("Read public completed market trades, not account fills. Pass the returned cursor for the next page.",
                   "/markets/trades", {"limit": LIMIT, "cursor": CURSOR, "ticker": TICKER, "min_ts": TS,
                                       "max_ts": TS, "is_block_trade": BOOL}, (), {"limit": 100}),
    "get_market_orderbook": ("Read the bid levels for one market.", "/markets/{ticker}/orderbook",
                             {"ticker": TICKER, "depth": {"type": "integer", "minimum": 0, "maximum": 100,
                                                          "default": 10}}, ("ticker",), {"depth": 10}),
    "get_market_orderbooks": ("Read the bid levels for up to ten markets.", "/markets/orderbooks",
                              {"tickers": TICKERS}, ("tickers",), {}),
    "get_market_candlesticks": ("Read recent OHLC candles for one market. Max 500 requested periods.",
                                "/series/{series_ticker}/markets/{ticker}/candlesticks",
                                {"series_ticker": TICKER, "ticker": TICKER, **CANDLES},
                                ("series_ticker", "ticker", *CANDLE_REQUIRED), {}),
    "get_market_candlesticks_batch": ("Read candles for up to ten markets. Max 500 periods across all tickers.",
                                      "/markets/candlesticks", {"market_tickers": TICKERS, **CANDLES},
                                      ("market_tickers", *CANDLE_REQUIRED), {}),
}

ROUTES.update(PUBLIC_ROUTES)
EXCLUDED_PUBLIC_PATHS = {route["path"] for route in CATALOG.values()
                         if route["method"] == "GET" and not route["signed"] and route.get("excluded")}
ROUTES = {name: route for name, route in ROUTES.items() if route[1] not in EXCLUDED_PUBLIC_PATHS}


def check(label, value, schema):
    kind = schema["type"]
    if type(value) is not {"string": str, "integer": int, "boolean": bool, "array": list}[kind]:
        raise ValueError(f"{label} must be {kind}")
    valid = value in schema["enum"] if "enum" in schema else True
    if kind == "string":
        valid &= schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 4096)
        if "pattern" in schema:
            valid &= re.fullmatch(schema["pattern"], value) is not None
    elif kind == "integer":
        valid &= schema.get("minimum", value) <= value <= schema.get("maximum", value)
    elif kind == "array":
        valid &= schema["minItems"] <= len(value) <= schema["maxItems"]
        if valid:
            for item in value:
                check(label + " item", item, schema["items"])
            valid &= len(value) == len(set(value))
    if not valid:
        raise ValueError(f"{label} is outside the supported values; see the tool's input schema")


def call_prediction(reader, name, args):
    _, path, properties, required, defaults = ROUTES[name]
    if not args.keys() <= properties.keys() or not set(required) <= args.keys():
        raise ValueError("Invalid tool arguments")
    query = {**defaults, **args}
    for key, value in query.items():
        check(key, value, properties[key])
    if "start_ts" in query:
        span = query["end_ts"] - query["start_ts"]
        seconds = 60 * query["period_interval"]
        count = len(query.get("market_tickers", [None]))
        if span <= 0 or ((span + seconds - 1) // seconds + 1) * count > 500:
            raise ValueError("Use start_ts < end_ts and request at most 500 candle periods across all tickers")
    for suffix in ("ts", "created_ts", "updated_ts", "close_ts", "settled_ts"):
        low, high = f"min_{suffix}", f"max_{suffix}"
        if low in query and high in query and query[low] > query[high]:
            raise ValueError(f"{low} must not exceed {high}")
    if name == "list_multivariate_events" and "series_ticker" in query and "collection_ticker" in query:
        raise ValueError("Use either series_ticker or collection_ticker, not both")
    if (name == "list_historical_markets" and "series_ticker" in query
            and {"tickers", "event_ticker", "mve_filter"} & query.keys()):
        raise ValueError("For historical markets, series_ticker cannot be combined with tickers, event_ticker, or mve_filter")
    if name == "list_markets":
        fields = [field for field in ("created", "updated", "close", "settled")
                  if {f"min_{field}_ts", f"max_{field}_ts"} & query.keys()]
        allowed_status = {"created": ("open", "unopened"), "updated": (),
                          "close": ("closed",), "settled": ("settled",)}
        if len(fields) > 1 or (fields and "status" in query and query["status"] not in allowed_status[fields[0]]):
            raise ValueError("Supply one compatible timestamp filter family; see the Kalshi Get Markets docs")
        if fields == ["updated"]:
            if ({"event_ticker", "tickers"} & query.keys() or query.get("mve_filter") == "only"
                    or ("series_ticker" in query and query.get("mve_filter") != "exclude")):
                raise ValueError("Updated-time filters require compatible market filters; see the Kalshi Get Markets docs")
    path = re.sub(r"{([a-z_]+)}", lambda match: query.pop(match.group(1)), path)
    for key in ({"list_markets": ("tickers",), "get_market_candlesticks_batch": ("market_tickers",)}
                .get(name, CSV_PARAMS.get(name, ()))):
        if key in query:
            query[key] = ",".join(query[key])
    series_limit = query.pop("limit") if name == "list_series" else None
    encoded = urlencode({key: str(val).lower() if type(val) is bool else val
                         for key, val in query.items()}, doseq=True)
    url = BASE_URL + path
    options = {"series_limit": series_limit} if series_limit is not None else {}
    data = reader.fetch(url + ("?" + encoded if encoded else ""), {}, **options)
    result = {"source": "Kalshi market-data REST", "data": data}
    if series_limit is not None:
        series = [] if "series" in data and data["series"] is None else data.get("series")
        if not isinstance(series, list):
            raise ValueError("Unexpected series list response")
        result["data"] = {"series": series[:series_limit], "truncated": len(series) > series_limit}
    if name == "list_markets" and len(data.get("markets", [])) > query["limit"]:
        # Kalshi ignores limit for an unpaged event-only query. Keep results bounded.
        result["data"] = {**data, "markets": data["markets"][:query["limit"]], "truncated": True}
    return result

