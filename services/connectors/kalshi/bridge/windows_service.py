"""Windows service entry point; reads only server-internal OAuth secrets."""

from __future__ import annotations

import json
import os
from pathlib import Path

import uvicorn


def external_path(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        raise RuntimeError("The secret file and OAuth store require absolute paths")
    resolved = path.resolve()
    app = Path(__file__).resolve().parents[1]
    if resolved.is_relative_to(app) or any((p / ".git").exists() for p in (resolved, *resolved.parents)):
        raise RuntimeError("Keep the secret file and OAuth store outside the application and Git")
    return resolved


def load_service_secrets() -> None:
    path = external_path(os.environ["KALSHI_BRIDGE_SECRET_FILE"])
    if not path.is_file():
        raise RuntimeError("The bridge secret file must be an existing file")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or set(data) != {
        "jwt_signing_key", "storage_key", "store_path"
    }:
        raise RuntimeError("The bridge secret file has invalid fields")
    for field in data.values():
        if not isinstance(field, str) or not field:
            raise RuntimeError("The bridge secret file has an invalid value")
    store_path = external_path(data["store_path"])
    os.environ["OAUTH_JWT_SIGNING_KEY"] = data["jwt_signing_key"]
    os.environ["OAUTH_STORAGE_KEY"] = data["storage_key"]
    os.environ["OAUTH_STORE_PATH"] = str(store_path)


def main() -> None:
    load_service_secrets()
    port = int(os.environ.get("KALSHI_BRIDGE_PORT", "8787"))
    if not 1 <= port <= 65535:
        raise RuntimeError("KALSHI_BRIDGE_PORT must be between 1 and 65535")
    uvicorn.run(
        "bridge.server:from_env", factory=True, host="127.0.0.1", port=port,
        workers=1, ws="none", server_header=False,
        access_log=False, log_level="warning", proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
    )


if __name__ == "__main__":
    main()
