"""Choose the Kalshi MCP transport from one explicit connection entry."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport


def select_transport(entry: dict) -> StdioTransport | StreamableHttpTransport:
    if entry == {"transport": "stdio"}:
        script = Path(__file__).resolve().with_name("stdio.py")
        return StdioTransport(
            command=sys.executable, args=["-I", "-B", str(script)],
            cwd=str(script.parents[1]), keep_alive=False,
        )
    if not isinstance(entry, dict) or entry.keys() != {"url"} or not isinstance(entry["url"], str):
        raise ValueError('Choose exactly {"transport":"stdio"} or {"url":"https://..."} in the configuration.')
    url = entry["url"]
    try:
        target = urlsplit(url)
        port = target.port
    except ValueError:
        raise ValueError("Configure a valid HTTPS connector URL.") from None
    if (target.scheme != "https" or not target.hostname or port == 0 or target.username is not None
            or target.password is not None or "?" in url or "#" in url
            or any(char.isspace() or ord(char) < 32 for char in url)):
        raise ValueError("Configure an HTTPS connector URL without credentials, a query, or a fragment.")
    return StreamableHttpTransport(url, auth="oauth")


async def check(transport: StdioTransport | StreamableHttpTransport, account: bool) -> int:
    mode = "stdio" if isinstance(transport, StdioTransport) else "streamable-http"
    async with Client(transport, mode="legacy", timeout=15, init_timeout=180) as client:
        tools = sorted(tool.name for tool in await client.list_tools())
        status = {"transport": mode, "tools": tools}
        if not account:
            print(json.dumps(status))
            return 0
        result = await client.call_tool("get_balance", {}, raise_on_error=False)
        status["signed_in_read"] = "failed" if result.is_error else "passed"
        print(json.dumps(status))
        return int(result.is_error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Local JSON file with one connector entry.")
    parser.add_argument("--check-account", action="store_true", help="Report whether a signed-in balance read works.")
    args = parser.parse_args()
    try:
        raw = json.loads(args.config.read_text(encoding="utf-8-sig"))
        transport = select_transport(raw)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Kalshi configuration failed: {exc}\n")
    try:
        return asyncio.run(check(transport, args.check_account))
    except KeyboardInterrupt:
        parser.exit(130, "Kalshi connector check cancelled.\n")
    except Exception:
        mode = "stdio" if isinstance(transport, StdioTransport) else "Streamable HTTP/OAuth"
        parser.exit(1, f"Kalshi {mode} connection or tool check failed.\n")


if __name__ == "__main__":
    raise SystemExit(main())
