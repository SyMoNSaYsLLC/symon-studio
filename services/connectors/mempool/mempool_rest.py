"""One-shot, credential-free reads from the configured Bitcoin mainnet Mempool API."""

import asyncio
from datetime import date as CalendarDate
from http.client import HTTPException
import json
import math
import re
from threading import BoundedSemaphore
from time import monotonic
from typing import Annotated, Literal, get_args
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import Field

from backend import Backend, compact, validate_address, validate_hash


TimePeriod = Literal["24h", "3d", "1w", "1m", "3m", "6m", "1y", "2y", "3y"]
Currency = Literal["USD", "EUR", "GBP", "CAD", "CHF", "AUD", "JPY"]
Index = Annotated[int, Field(strict=True, ge=0, le=4_294_967_295)]
TIME_PERIODS = frozenset(get_args(TimePeriod))
CURRENCIES = frozenset(get_args(Currency))
TIMEOUT = 8
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_TXID_SAMPLE = 8
SLOTS = BoundedSemaphore(3)


class ReadError(Exception):
    """A bounded backend GET failed."""


class NotFound(ReadError):
    pass


class AccessDenied(ReadError):
    pass


class RateLimited(ReadError):
    pass


class ReadTimeout(ReadError):
    pass


class TransportError(ReadError):
    pass


class InvalidResponse(ReadError):
    pass


class ResponseTooLarge(ReadError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _index(value):
    if type(value) is not int or not 0 <= value <= 4_294_967_295:
        raise ValueError("Expected a non-negative 32-bit integer.")
    return value


def _period(value):
    if not isinstance(value, str) or value not in TIME_PERIODS:
        raise ValueError("Choose a documented mining time period.")
    return value


def _timestamp(day):
    if not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        raise ValueError("Supply a date as YYYY-MM-DD.")
    try:
        days = (CalendarDate.fromisoformat(day) - CalendarDate(1970, 1, 1)).days
    except ValueError:
        raise ValueError("Supply a valid UTC calendar date.") from None
    if days <= 0:
        raise ValueError("Supply a date after 1970-01-01.")
    return days * 86_400


def _reject_constant(_value):
    raise ValueError("Non-finite JSON value.")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number.")
    return number


def _parse(body, kind):
    try:
        if kind in {"object", "items", "ids"}:
            data = json.loads(body.decode("utf-8"), parse_constant=_reject_constant, parse_float=_finite_float)
            if kind == "object" and isinstance(data, dict):
                return data
            if kind == "items" and isinstance(data, list) and all(isinstance(x, dict) for x in data):
                return data
            if kind == "ids" and isinstance(data, list):
                for value in data:
                    validate_hash(value)
                return data
        else:
            text = body.decode("ascii").strip()
            if kind == "height" and re.fullmatch(r"[0-9]{1,10}", text):
                return _index(int(text))
            if kind == "hash":
                return validate_hash(text)
            if kind == "header" and re.fullmatch(r"[0-9a-f]{160}", text):
                return text
            if kind == "hex" and len(text) % 2 == 0 and re.fullmatch(r"[0-9a-f]+", text):
                return text
    except (ValueError, TypeError, RecursionError, OverflowError):
        pass
    raise InvalidResponse("Invalid response: unexpected Mempool data format.")


def _read_body(response, deadline):
    length = response.headers.get("Content-Length")
    if length is not None:
        if not re.fullmatch(r"[0-9]{1,20}", length):
            raise InvalidResponse("Invalid response: malformed content length.")
        if int(length) > MAX_RESPONSE_BYTES:
            raise ResponseTooLarge("Response too large: backend exceeded the read limit.")
    data = bytearray()
    while monotonic() < deadline:
        piece = response.read1(min(65536, MAX_RESPONSE_BYTES + 1 - len(data)))
        if not piece:
            if length is not None and len(data) != int(length):
                raise InvalidResponse("Invalid response: incomplete backend data.")
            return data
        data.extend(piece)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ResponseTooLarge("Response too large: backend exceeded the read limit.")
    raise ReadTimeout("Timeout: backend read exceeded its deadline.")


def _read_url(api_url, path, kind, deadline):
    try:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ReadTimeout("Timeout: backend read exceeded its deadline.")
        media = "application/json" if kind in {"object", "items", "ids"} else "text/plain"
        request = Request(api_url + path, headers={"Accept": media}, method="GET")
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=remaining) as response:
            media_types = response.headers.get_all("Content-Type", [])
            if (response.status != 200 or len(media_types) != 1
                    or media_types[0].split(";", 1)[0].strip().lower() != media):
                raise InvalidResponse("Invalid response: unexpected HTTP status or content type.")
            return _parse(_read_body(response, deadline), kind)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if code == 404:
            raise NotFound("Not found: the requested Bitcoin record is unavailable.") from None
        if code in (401, 403):
            raise AccessDenied("Access denied: the backend refused this credential-free read.") from None
        if code == 429:
            raise RateLimited("Rate limited: wait before requesting another snapshot.") from None
        raise TransportError(f"Backend returned HTTP {code}.") from None
    except TimeoutError:
        raise ReadTimeout("Timeout: the backend did not respond in time.") from None
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ReadTimeout("Timeout: the backend did not respond in time.") from None
        raise TransportError("Transport error: the configured backend is unavailable.") from None
    except (HTTPException, OSError):
        raise TransportError("Transport error: the configured backend is unavailable.") from None


def read_genesis(api_url: str) -> str:
    """Read the fixed genesis hash on a self-hosted backend before using it."""
    return _read_url(api_url, "/block-height/0", "hash", monotonic() + TIMEOUT)


def _fetch(backend, path, kind):
    if not SLOTS.acquire(blocking=False):
        raise RateLimited("Busy: too many concurrent Mempool reads.")
    try:
        deadline = monotonic() + TIMEOUT
        backend.ensure_mainnet()
        return _read_url(backend.api_url, path, kind, deadline)
    finally:
        SLOTS.release()


class Rest:
    def __init__(self, backend: Backend):
        self._backend = backend

    async def _snapshot(self, path, kind="object"):
        try:
            async with asyncio.timeout(TIMEOUT):
                raw = await asyncio.to_thread(_fetch, self._backend, path, kind)
        except TimeoutError:
            raise ReadTimeout("Timeout: backend read exceeded its deadline.") from None
        sample = raw[:MAX_TXID_SAMPLE] if kind == "ids" else raw
        data, truncated = compact(sample)
        result = {"source": self._backend.source, "data": data, "truncated": truncated}
        if isinstance(raw, list):
            result["count"] = len(raw)
            result["truncated"] |= len(sample) < len(raw)
        if kind == "hex":
            result["hex_chars"] = len(raw)
            if truncated and len(data) % 2:
                result["data"] = data[:-1]
        return result

    async def get_difficulty_adjustment(self) -> dict[str, object]:
        """Read the current mainnet difficulty-adjustment estimate."""
        return await self._snapshot("/v1/difficulty-adjustment")

    async def get_price(self) -> dict[str, object]:
        """Read the current BTC exchange rates and their timestamp."""
        return await self._snapshot("/v1/prices")

    async def get_historical_price(self, currency: Currency, date: str) -> dict[str, object]:
        """Read the historical BTC price for one currency at midnight UTC on YYYY-MM-DD."""
        if not isinstance(currency, str) or currency not in CURRENCIES:
            raise ValueError("Choose a supported currency code.")
        query = urlencode({"currency": currency, "timestamp": _timestamp(date)})
        return await self._snapshot("/v1/historical-price?" + query)

    async def get_recommended_fees(self) -> dict[str, object]:
        """Read current confirmation-target fee estimates in sat/vB."""
        return await self._snapshot("/v1/fees/recommended")

    async def get_mempool_blocks_fees(self) -> dict[str, object]:
        """Read projected mempool block sizes and fee rates."""
        return await self._snapshot("/v1/fees/mempool-blocks", "items")

    async def get_mining_pools(self, time_period: TimePeriod) -> dict[str, object]:
        """Read pool rankings for the selected trailing mining period."""
        return await self._snapshot(f"/v1/mining/pools/{_period(time_period)}")

    async def get_mining_pool(self, slug: str) -> dict[str, object]:
        """Read statistics for a mining pool identified by its Mempool slug."""
        if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", slug):
            raise ValueError("Supply a pool slug using lowercase letters, digits, or hyphens.")
        return await self._snapshot(f"/v1/mining/pool/{slug}")

    async def get_mining_blocks_fees(self, time_period: TimePeriod) -> dict[str, object]:
        """Sample historical block fees for the selected trailing mining period."""
        return await self._snapshot(f"/v1/mining/blocks/fees/{_period(time_period)}", "items")

    async def get_mempool_info(self) -> dict[str, object]:
        """Read the size, fee distribution, and transaction count of the mempool."""
        return await self._snapshot("/mempool")

    async def get_mempool_recent(self) -> dict[str, object]:
        """Read recently seen unconfirmed transactions."""
        return await self._snapshot("/mempool/recent", "items")

    async def get_mempool_txids(self) -> dict[str, object]:
        """Count mempool transactions and sample up to eight IDs, withholding at least one when nonempty."""
        result = await self._snapshot("/mempool/txids", "ids")
        if result["count"] and len(result["data"]) == result["count"]:
            result["data"].pop()
            result["truncated"] = True
        return result

    async def get_blocks(self, start_height: Index | None = None) -> dict[str, object]:
        """Read a bounded list of recent blocks, optionally beginning at a given height."""
        path = "/v1/blocks" if start_height is None else f"/v1/blocks/{_index(start_height)}"
        return await self._snapshot(path, "items")

    async def get_block(self, block_hash: str) -> dict[str, object]:
        """Read the Esplora block record for the given block hash."""
        return await self._snapshot(f"/block/{validate_hash(block_hash)}")

    async def get_block_txids(self, block_hash: str) -> dict[str, object]:
        """Count block transactions and return up to eight transaction IDs from the start."""
        return await self._snapshot(f"/block/{validate_hash(block_hash)}/txids", "ids")

    async def get_block_txs(self, block_hash: str, start_index: Index = 0) -> dict[str, object]:
        """Read a compact transaction page from a block, starting at a multiple of 25."""
        index = _index(start_index)
        if index % 25:
            raise ValueError("The starting transaction index must be a multiple of 25.")
        return await self._snapshot(f"/block/{validate_hash(block_hash)}/txs/{index}", "items")

    async def get_block_status(self, block_hash: str) -> dict[str, object]:
        """Read the block's current chain status."""
        return await self._snapshot(f"/block/{validate_hash(block_hash)}/status")

    async def get_block_header(self, block_hash: str) -> dict[str, object]:
        """Read the 80-byte serialized block header as hexadecimal text."""
        return await self._snapshot(f"/block/{validate_hash(block_hash)}/header", "header")

    async def get_block_txid_by_index(self, block_hash: str, index: Index) -> dict[str, object]:
        """Read the transaction ID at one zero-based block index."""
        return await self._snapshot(f"/block/{validate_hash(block_hash)}/txid/{_index(index)}", "hash")

    async def get_block_tip_height(self) -> dict[str, object]:
        """Read the current Bitcoin mainnet tip height."""
        return await self._snapshot("/blocks/tip/height", "height")

    async def get_block_tip_hash(self) -> dict[str, object]:
        """Read the current Bitcoin mainnet tip block hash."""
        return await self._snapshot("/blocks/tip/hash", "hash")

    async def get_block_by_height(self, height: Index) -> dict[str, object]:
        """Read the main-chain block hash at a given height."""
        return await self._snapshot(f"/block-height/{_index(height)}", "hash")

    async def get_address_info(self, address: str) -> dict[str, object]:
        """Read confirmed and mempool statistics for one Bitcoin mainnet address."""
        return await self._snapshot(f"/address/{validate_address(address)}")

    async def get_address_txs(self, address: str) -> dict[str, object]:
        """Read a bounded page of confirmed and mempool transactions for an address."""
        return await self._snapshot(f"/address/{validate_address(address)}/txs", "items")

    async def get_address_txs_chain(self, address: str) -> dict[str, object]:
        """Read a bounded page of confirmed address transactions."""
        return await self._snapshot(f"/address/{validate_address(address)}/txs/chain", "items")

    async def get_address_txs_mempool(self, address: str) -> dict[str, object]:
        """Read a bounded page of unconfirmed address transactions."""
        return await self._snapshot(f"/address/{validate_address(address)}/txs/mempool", "items")

    async def get_address_utxo(self, address: str) -> dict[str, object]:
        """Read a bounded sample of unspent outputs for an address."""
        return await self._snapshot(f"/address/{validate_address(address)}/utxo", "items")

    async def get_tx_info(self, txid: str) -> dict[str, object]:
        """Read the transaction and its confirmation status as compact JSON."""
        return await self._snapshot(f"/tx/{validate_hash(txid)}")

    async def get_tx_status(self, txid: str) -> dict[str, object]:
        """Read transaction confirmation and block status."""
        return await self._snapshot(f"/tx/{validate_hash(txid)}/status")

    async def get_tx_hex(self, txid: str) -> dict[str, object]:
        """Read serialized transaction hex. Large results contain an explicitly marked prefix."""
        return await self._snapshot(f"/tx/{validate_hash(txid)}/hex", "hex")

    async def get_tx_outspend(self, txid: str, vout: Index) -> dict[str, object]:
        """Read spending status for one transaction output."""
        return await self._snapshot(f"/tx/{validate_hash(txid)}/outspend/{_index(vout)}")

    async def get_tx_outspends(self, txid: str) -> dict[str, object]:
        """Read a bounded list of spending records for a transaction's outputs."""
        return await self._snapshot(f"/tx/{validate_hash(txid)}/outspends", "items")

    async def get_tx_merkleblock_proof(self, txid: str) -> dict[str, object]:
        """Read serialized Merkle inclusion proof hex. Check truncated before using it as a proof."""
        return await self._snapshot(f"/tx/{validate_hash(txid)}/merkleblock-proof", "hex")
