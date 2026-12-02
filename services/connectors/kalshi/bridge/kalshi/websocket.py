"""Bounded samples from documented Kalshi Predictions WebSocket channels."""
import json
import re
import time
from threading import BoundedSemaphore

PATH = "/trade-api/ws/v2"
HOST = {"production": "wss://external-api-ws.kalshi.com",
        "demo": "wss://external-api-ws.demo.kalshi.co"}
USER_HOST = {"production": "wss://user-ws.kalshi.com",
             "demo": "wss://user-ws.demo.kalshi.co"}
CHANNELS = {
    "ticker": ("ticker",), "trade": ("trade",),
    "orderbook_delta": ("orderbook_snapshot", "orderbook_delta"),
    "cfbenchmarks_value": ("cfbenchmarks_value",),
    "cfbenchmarks_value_5hz": ("cfbenchmarks_value_5hz",),
    "pyth_value": ("pyth_value",),
    "fill": ("fill",), "market_positions": ("market_position",),
    "market_lifecycle_v2": ("market_lifecycle_v2", "event_lifecycle", "event_fee_update"),
    "multivariate_market_lifecycle": ("multivariate_market_lifecycle",),
    "communications": (),
    "order_group_updates": ("order_group_updates",),
    "user_orders": ("user_order",),
}
SELECTOR = {"ticker": "market_tickers", "trade": "market_tickers",
            "orderbook_delta": "market_tickers",
            "cfbenchmarks_value": "index_ids", "cfbenchmarks_value_5hz": "index_ids",
            "pyth_value": "underlying_tickers"}
CONTROL = {"subscribed", "unsubscribed", "ok", "list_subscriptions"}
CONCURRENCY = BoundedSemaphore(2)


def sample(credentials, channel, symbols, *, connect=None, seconds=4, limit=10):
    if channel not in CHANNELS:
        raise ValueError("Choose a supported Kalshi Predictions channel")
    selector = SELECTOR.get(channel)
    if selector:
        if not isinstance(symbols, list) or not 1 <= len(symbols) <= 10 or any(
                not isinstance(x, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}", x)
                or x.lower() == "all" for x in symbols):
            raise ValueError(f"Supply one to ten exact {selector}")
    elif symbols:
        raise ValueError("This sample channel does not accept a symbol filter")
    if connect is None:
        from websockets.sync.client import connect
    base = USER_HOST if channel in ("fill", "user_orders") else HOST
    params = {"channels": [channel]}
    if selector:
        params[selector] = symbols
    messages = []
    if not CONCURRENCY.acquire(blocking=False):
        raise ValueError("Too many active WebSocket samples")
    try:
        with connect(base[credentials.environment] + PATH, additional_headers=credentials.headers(PATH),
                     open_timeout=5, close_timeout=1, max_size=65536,
                     proxy=None, compression=None) as ws:
            ws.send(json.dumps({"id": 1, "cmd": "subscribe", "params": params}))
            deadline = time.monotonic() + seconds
            for _ in range(120):
                remaining = deadline - time.monotonic()
                if remaining <= 0 or len(messages) >= limit:
                    break
                try:
                    raw = ws.recv(timeout=remaining)
                except TimeoutError:
                    break
                frame = json.loads(raw)
                if not isinstance(frame, dict):
                    continue
                kind = frame.get("type")
                if kind == "error":
                    raise ValueError("Kalshi rejected the subscription; check your key or entitlement")
                if kind in CONTROL or not isinstance(frame.get("msg"), dict):
                    continue
                if kind in CHANNELS[channel] or (channel == "communications" and isinstance(kind, str)
                        and kind.startswith(("rfq_", "quote_", "batch_quote_"))):
                    messages.append({"type": kind, "msg": frame["msg"]})
    except ValueError:
        raise
    except Exception:
        raise ValueError("Kalshi WebSocket did not complete; check connectivity, key and entitlements") from None
    finally:
        CONCURRENCY.release()
    return {"source": f"Kalshi {credentials.environment} Predictions WebSocket",
            "channel": channel, "messages": messages, "continuous": False}
