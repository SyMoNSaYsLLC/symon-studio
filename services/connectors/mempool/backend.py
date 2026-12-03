"""Operator-selected Bitcoin mainnet upstream. Tool arguments never choose a destination."""
from dataclasses import dataclass, field
import ipaddress
import json
import os
import re
from threading import Lock
from urllib.parse import urlsplit, urlunsplit

PUBLIC_API = "https://mempool.space/api"
GENESIS = "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"


class BackendPolicyError(ValueError):
    """Configuration or network identity failed a fixed policy check."""


def _url_parts(url, schemes):
    invalid = "Use an absolute operator URL with a valid host and port, without credentials, query or fragment."
    if (not isinstance(url, str) or not url.isascii() or not url.isprintable()
            or any(c.isspace() or c in "\\?#@%" for c in url)):
        raise BackendPolicyError(invalid)
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
        if (parts.scheme not in schemes or not host or parts.netloc.endswith(":")
                or port == 0 or parts.username is not None or parts.password is not None):
            raise ValueError
        if parts.netloc.startswith("["):
            ipaddress.IPv6Address(host)
            if not re.fullmatch(r"\[[0-9A-Fa-f:.\d]+\](?::[0-9]+)?", parts.netloc):
                raise ValueError
        elif (len(host) > 253 or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                                     for label in host.split("."))):
            raise ValueError
        if "//" in parts.path or any(seg in (".", "..") for seg in parts.path.split("/")):
            raise ValueError
        if not re.fullmatch(r"[/A-Za-z0-9_.~-]*", parts.path):
            raise ValueError
    except ValueError:
        raise BackendPolicyError(invalid) from None
    return parts


def validate_hosted_url(url: str) -> str:
    """Validate an operator-supplied HTTPS MCP endpoint for the hosted connection example."""
    _url_parts(url, {"https"})
    return url


def validate_hash(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Supply a 64-character lowercase hexadecimal Bitcoin hash.")
    return value


def validate_address(value: str) -> str:
    if isinstance(value, str) and value.isascii() and len(value) <= 74:
        if re.fullmatch(r"[13][1-9A-HJ-NP-Za-km-z]{25,34}", value):
            return value
        if (value == value.lower() or value == value.upper()) and re.fullmatch(r"bc1[ac-hj-np-z02-9]{11,71}", value.lower()):
            return value.lower()
    raise ValueError("Supply one Bitcoin mainnet Base58 or Bech32 address.")


@dataclass(frozen=True)
class Backend:
    source: str
    api_url: str = field(repr=False)
    ws_url: str = field(repr=False)
    _identity_lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)
    _mainnet_verified: bool = field(default=False, init=False, repr=False, compare=False)

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        mode, base = env.get("SYMON_MEMPOOL_BACKEND"), env.get("SYMON_MEMPOOL_BASE_URL")
        if mode == "public":
            if base:
                raise BackendPolicyError("Unset SYMON_MEMPOOL_BASE_URL when selecting public.")
            api_url = PUBLIC_API
        elif mode == "self_hosted":
            if not base:
                raise BackendPolicyError("Set SYMON_MEMPOOL_BASE_URL for self_hosted.")
            api_url = base
        else:
            raise BackendPolicyError("Set SYMON_MEMPOOL_BACKEND to public or self_hosted.")
        parts = _url_parts(api_url, {"http", "https"})
        path = parts.path.removesuffix("/")
        if not path.endswith("/api"):
            raise BackendPolicyError("The Mempool base URL must end in /api.")
        ws_scheme = "wss" if parts.scheme == "https" else "ws"
        return cls(mode, urlunsplit(parts._replace(path=path)),
                   urlunsplit(parts._replace(scheme=ws_scheme, path=path + "/v1/ws")))

    def ensure_mainnet(self):
        """On the first self-hosted read, pin the network by its genesis block hash."""
        if self.source == "public" or self._mainnet_verified:
            return
        from mempool_rest import read_genesis
        if not self._identity_lock.acquire(timeout=1):
            raise BackendPolicyError("The Bitcoin network identity check is busy. Retry shortly.")
        try:
            if not self._mainnet_verified:
                if read_genesis(self.api_url) != GENESIS:
                    raise BackendPolicyError("The configured backend did not identify Bitcoin mainnet.")
                object.__setattr__(self, "_mainnet_verified", True)
        finally:
            self._identity_lock.release()


def compact(value, budget=4200):
    """Bound nested JSON for Studio's serialized context. Return (data, was_shortened)."""
    def size(item):
        return len(json.dumps(item, ensure_ascii=False, allow_nan=False))

    def clip(item, room, depth):
        if isinstance(item, str):
            prefix = item[:max(0, room - 2)]  # Account for JSON's enclosing quotes.
            if size(prefix) > room:
                used = 2
                for index, char in enumerate(prefix):
                    used += size(char) - 2
                    if used > room:
                        prefix = prefix[:index]
                        break
            return prefix, prefix != item
        if not isinstance(item, (dict, list)):
            return item, False
        mapping = isinstance(item, dict)
        result = {} if mapping else []
        if depth >= 6:
            return result, bool(item)
        shortened = False
        available = room - 2
        for i, (key, entry) in enumerate(item.items() if mapping else enumerate(item)):
            if i >= (40 if mapping else 16) or available < 8:
                shortened = True
                break
            if mapping and len(key) > 96:
                shortened = True
                continue
            overhead = (2 if result else 0) + (size(key) + 2 if mapping else 0)
            remaining = available - overhead
            if remaining < 6:
                shortened = True
                continue
            # Leave space for siblings when one nested field is a large transaction or array.
            allowance = remaining
            if isinstance(entry, (dict, list)) and len(item) > i + 1:
                allowance = min(remaining, max(160, remaining // 2))
            # A shortened hash or address would look valid to a reader. Only top-level hex
            # results intentionally return prefixes. Nested scalar values stay whole.
            if isinstance(entry, str) and (len(entry) > allowance or size(entry) > allowance):
                shortened = True
                if mapping:
                    continue
                break
            child, clipped = clip(entry, allowance, depth + 1)
            cost = overhead + size(child)
            if cost > available:
                shortened = True
                continue
            if mapping:
                result[key] = child
            else:
                result.append(child)
            available -= cost
            shortened |= clipped
        return result, shortened

    return clip(value, budget, 0)
