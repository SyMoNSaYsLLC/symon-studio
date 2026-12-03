"""Take a short, read-only sample from one configured Bitcoin WebSocket."""

import asyncio
import json
from threading import BoundedSemaphore
from typing import Annotated, Literal

from pydantic import Field
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from backend import Backend, compact, validate_address, validate_hash
from mempool_rest import TIMEOUT as IDENTITY_TIMEOUT

Stream = Literal["blocks", "stats", "mempool-blocks", "track-address", "track-tx",
                 "track-mempool-txids", "track-rbf"]
FrameLimit = Annotated[int, Field(strict=True, ge=1, le=4)]
Duration = Annotated[int, Field(strict=True, ge=1, le=5)]

MAX_MESSAGES = 24
MAX_MESSAGE_BYTES = 1024 * 1024
_slots = BoundedSemaphore(2)

# A single backend message may mix several channels. Return only the selected one.
_FIELDS = {
    "blocks": ("block", "blocks"),
    "stats": ("mempoolInfo", "vBytesPerSecond", "fees", "da"),
    "mempool-blocks": ("mempool-blocks",),
    "track-address": ("address-transactions", "block-transactions", "address-removed-transactions"),
    "track-tx": ("tx", "txPosition", "txConfirmed", "rbfInfo", "rbfTransaction", "utxoSpent"),
    "track-mempool-txids": ("mempool-txids",),
    "track-rbf": ("rbfLatest",),
}


class StreamError(RuntimeError):
    """A bounded sample could not complete. Messages are safe to return to MCP."""


class _FixedConnection(connect):
    def process_redirect(self, exc):
        # websockets 16 otherwise follows handshake redirects to a different host.
        return exc


def _subscription(stream, symbol):
    if stream not in _FIELDS:
        raise ValueError("Choose a supported Bitcoin stream.")
    if stream == "track-address":
        return {stream: validate_address(symbol)}
    if stream == "track-tx":
        return {stream: validate_hash(symbol)}
    if symbol is not None:
        raise ValueError("Only track-address and track-tx accept a symbol.")
    if stream == "track-mempool-txids":
        return {stream: True}
    if stream == "track-rbf":
        return {stream: "all"}
    return {"action": "want", "data": [stream]}


def _select(raw, stream):
    if not isinstance(raw, str):
        raise StreamError("Invalid response: expected a text WebSocket message.")
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        raise StreamError("Invalid response: malformed WebSocket message.") from None
    if not isinstance(message, dict):
        raise StreamError("Invalid response: expected a WebSocket object.")
    if "error" in message:
        raise StreamError("Subscription rejected by the configured backend.")
    return {key: message[key] for key in _FIELDS[stream] if key in message}


class Streams:
    def __init__(self, backend: Backend):
        self.backend = backend

    async def sample_stream(self, stream: Stream, symbol: str | None = None,
                            limit: FrameLimit = 2, seconds: Duration = 4) -> dict[str, object]:
        """Take a bounded sample of a live Bitcoin stream and close it; this is not a continuous feed.

        Supply one mainnet address for track-address or one transaction ID for track-tx.
        Other streams take no symbol. A quiet interval can return zero frames.
        """
        subscription = _subscription(stream, symbol)
        if type(limit) is not int or not 1 <= limit <= 4:
            raise ValueError("limit must be an integer from 1 through 4.")
        if type(seconds) is not int or not 1 <= seconds <= 5:
            raise ValueError("seconds must be an integer from 1 through 5.")
        if not _slots.acquire(blocking=False):
            raise StreamError("Busy: two Bitcoin WebSocket samples are already active.")
        try:
            try:
                async with asyncio.timeout(IDENTITY_TIMEOUT):
                    await asyncio.to_thread(self.backend.ensure_mainnet)
            except TimeoutError:
                raise StreamError("Timeout: could not verify Bitcoin mainnet in time.") from None
            return await self._collect(stream, subscription, limit, seconds)
        finally:
            _slots.release()

    async def _collect(self, stream, subscription, limit, seconds):
        frames = []
        truncated = False
        try:
            async with _FixedConnection(
                self.backend.ws_url, proxy=None, compression=None, open_timeout=4,
                close_timeout=1, ping_interval=None, max_size=MAX_MESSAGE_BYTES, max_queue=2,
            ) as socket:
                async with asyncio.timeout(1):
                    await socket.send(json.dumps(subscription))
                try:
                    async with asyncio.timeout(seconds):
                        for _ in range(MAX_MESSAGES):
                            selected = _select(await socket.recv(), stream)
                            if selected:
                                try:
                                    frame, shortened = compact(selected, budget=3400 // limit)
                                except (ValueError, RecursionError):
                                    raise StreamError("Invalid response: non-finite or malformed Bitcoin data.") from None
                                frames.append(frame)
                                truncated |= shortened
                                if len(frames) == limit:
                                    truncated = True
                                    break
                        else:
                            truncated = True
                except TimeoutError:
                    pass  # A quiet observation window is a valid sample.
        except InvalidStatus as exc:
            status = exc.response.status_code
            if status == 429:
                raise StreamError("Rate limited: try the Bitcoin stream later.") from None
            if status in (401, 403):
                raise StreamError("Access denied to this Bitcoin stream.") from None
            if status == 404:
                raise StreamError("Not found: Bitcoin WebSocket endpoint.") from None
            raise StreamError("Bitcoin WebSocket handshake rejected.") from None
        except TimeoutError:
            raise StreamError("Timeout: Bitcoin WebSocket did not open or subscribe in time.") from None
        except ConnectionClosed as exc:
            if exc.sent is not None and exc.sent.code == 1009:
                raise StreamError("Size limit: Bitcoin WebSocket message exceeded the byte cap.") from None
            raise StreamError("Disconnected: Bitcoin WebSocket closed during the sample.") from None
        except (WebSocketException, OSError):
            raise StreamError("Unavailable: could not read the configured Bitcoin WebSocket.") from None
        return {"source": self.backend.source, "stream": stream, "frames": frames,
                "continuous": False, "truncated": truncated}
