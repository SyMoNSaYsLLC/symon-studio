"""Small, loopback-only JSON client shared by the launcher and smoke test."""
from __future__ import annotations

import json
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .config import HOST
MAX_REPLY_BYTES = 1024 * 1024


class ProbeError(RuntimeError):
    """A local llama-server probe failed."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(port: int, path: str, *, payload: dict | None = None, timeout=3) -> dict:
    """Do not inherit localhost proxies or follow redirects away from this server."""
    if not 1 <= port <= 65535 or not path.startswith("/") or path.startswith("//"):
        raise ValueError("invalid loopback probe parameters")
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(
        f"http://{HOST}:{port}{path}",
        data=data,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=timeout) as response:
            if response.status != 200:
                raise ProbeError(f"{path} returned HTTP {response.status}")
            body = response.read(MAX_REPLY_BYTES + 1)
        if len(body) > MAX_REPLY_BYTES:
            raise ProbeError(f"{path} response exceeded 1 MiB")
        result = json.loads(body)
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        raise ProbeError(f"{path}: {exc}") from exc
    if not isinstance(result, dict):
        raise ProbeError(f"{path}: expected a JSON object")
    return result


def ready(port: int, timeout: float = 1) -> bool:
    return request_json(port, "/health", timeout=timeout).get("status") == "ok"


def has_model(port: int, alias: str, timeout: float = 3) -> bool:
    models = request_json(port, "/v1/models", timeout=timeout).get("data")
    return isinstance(models, list) and any(
        isinstance(model, dict) and model.get("id") == alias for model in models
    )
