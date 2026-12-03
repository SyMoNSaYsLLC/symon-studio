"""Exercise actual MCP clients and child servers. Only explicit flags contact live backends."""

import argparse
import asyncio
from contextlib import asynccontextmanager, contextmanager
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sys
import threading

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import get_default_environment, stdio_client
from mcp.client.streamable_http import streamable_http_client

HERE = Path(__file__).resolve().parent
LOCAL_URL = "http://127.0.0.1:8768/mcp"
GENESIS = "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"
FIXTURE_HEIGHT = 867530
FEE_KEYS = {"fastestFee", "halfHourFee", "hourFee", "economyFee", "minimumFee"}
EXPECTED_TOOLS = {
    "get_difficulty_adjustment", "get_price", "get_historical_price",
    "get_recommended_fees", "get_mempool_blocks_fees",
    "get_mining_pools", "get_mining_pool", "get_mining_blocks_fees",
    "get_mempool_info", "get_mempool_recent", "get_mempool_txids",
    "get_blocks", "get_block", "get_block_txids", "get_block_txs",
    "get_block_status", "get_block_header", "get_block_txid_by_index",
    "get_block_tip_height", "get_block_tip_hash", "get_block_by_height",
    "get_address_info", "get_address_txs", "get_address_txs_chain",
    "get_address_txs_mempool", "get_address_utxo", "get_tx_info",
    "get_tx_status", "get_tx_hex", "get_tx_outspend", "get_tx_outspends",
    "get_tx_merkleblock_proof", "sample_stream",
}
DATA_PARAMETERS = {
    "currency", "date", "time_period", "slug", "start_height", "height", "block_hash",
    "start_index", "index", "address", "txid", "vout", "stream", "symbol", "limit", "seconds",
}


class Fixture(BaseHTTPRequestHandler):
    """Only three fixed GET fixtures, including mainnet identity for self-hosted mode."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        responses = {
            "/api/block-height/0": ("text/plain", GENESIS.encode()),
            "/api/blocks/tip/height": ("text/plain", str(FIXTURE_HEIGHT).encode()),
            "/api/v1/fees/recommended": ("application/json", json.dumps(dict.fromkeys(FEE_KEYS, 1)).encode()),
        }
        if self.path not in responses:
            self.send_error(404)
            return
        media_type, body = responses[self.path]
        self.send_response(200)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def backend_settings(args):
    if args.public:
        yield {"SYMON_MEMPOOL_BACKEND": "public"}
    elif args.self_hosted:
        base = os.environ.get("SYMON_MEMPOOL_BASE_URL")
        if not base:
            raise SystemExit("--self-hosted requires SYMON_MEMPOOL_BASE_URL")
        yield {"SYMON_MEMPOOL_BACKEND": "self_hosted", "SYMON_MEMPOOL_BASE_URL": base}
    else:
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as fixture:
            thread = threading.Thread(target=fixture.serve_forever, daemon=True)
            thread.start()
            try:
                yield {"SYMON_MEMPOOL_BACKEND": "self_hosted",
                       "SYMON_MEMPOOL_BASE_URL": f"http://127.0.0.1:{fixture.server_port}/api"}
            finally:
                fixture.shutdown()
                thread.join()


@asynccontextmanager
async def stdio_session(env):
    params = StdioServerParameters(command=sys.executable, args=["-B", str(HERE / "server.py")], env=env)
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=30)) as session:
            await session.initialize()
            yield session


@asynccontextmanager
async def http_session(env):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-B", str(HERE / "http_server.py"),
        env={**get_default_environment(), **env},
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        # Only connect after this child reports a successful bind. An occupied port fails here.
        async with asyncio.timeout(30):
            async for line in process.stderr:
                if b"Uvicorn running on" in line and b"http://127.0.0.1:8768" in line:
                    break
            else:
                raise RuntimeError("The smoke child could not start on 127.0.0.1:8768. Check configuration and port availability.")
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=25) as http:
            for header, value, status in (
                ("Host", "unapproved.invalid", 421),
                ("Origin", "https://unapproved.invalid", 403),
            ):
                response = await http.post(LOCAL_URL, headers={header: value}, json={})
                assert response.status_code == status, f"Unexpected {header} validation status {response.status_code}"
            async with streamable_http_client(LOCAL_URL, http_client=http) as (reader, writer, _):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=30)) as session:
                    await session.initialize()
                    yield session
    finally:
        if process.returncode is None:
            process.terminate()
        try:
            await asyncio.wait_for(process.communicate(), timeout=5)
        except TimeoutError:
            process.kill()
            await process.communicate()


async def check_catalog(session):
    tools = (await session.list_tools()).tools
    assert len(tools) == len(EXPECTED_TOOLS) and {t.name for t in tools} == EXPECTED_TOOLS
    for tool in tools:
        a = tool.annotations
        assert a and a.readOnlyHint and a.idempotentHint and a.destructiveHint is False and a.openWorldHint is False, tool.name
        assert set(tool.inputSchema.get("properties", {})) <= DATA_PARAMETERS, tool.name
    return {tool.name: tool.inputSchema for tool in tools}


async def call(session, name, arguments=None):
    response = await session.call_tool(name, arguments or {})
    if response.isError:
        detail = " ".join(part.text for part in response.content if part.type == "text")
        raise RuntimeError(f"{name}: {detail}")
    data = response.structuredContent
    assert isinstance(data, dict) and isinstance(data.get("truncated"), bool), name
    assert len(json.dumps(data, ensure_ascii=False)) <= 5600, f"{name} exceeded Studio's output budget"
    return data


async def snapshots(session, fixture):
    height = (await call(session, "get_block_tip_height"))["data"]
    assert type(height) is int and height > 0
    if fixture:
        assert height == FIXTURE_HEIGHT, "Expected the isolated test fixture"
    fees = (await call(session, "get_recommended_fees"))["data"]
    assert isinstance(fees, dict) and FEE_KEYS <= fees.keys()
    assert all(type(fees[k]) in (int, float) and fees[k] >= 0 for k in FEE_KEYS)


async def fail_closed():
    # Binding without listen() reserves a loopback port that cannot accept a connection.
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{unavailable.getsockname()[1]}/api"
        async with stdio_session({"SYMON_MEMPOOL_BACKEND": "self_hosted", "SYMON_MEMPOOL_BASE_URL": base}) as session:
            failure = await session.call_tool("get_block_tip_height", {})
            assert failure.isError and not failure.structuredContent, "Unreachable self-hosted backend returned data"
            assert "127.0.0.1" not in str(failure.content), "Backend address was disclosed"
    print("PASS unreachable self-hosted backend returned an MCP error")


async def all_paths(session):
    """Once per selected live run, query every snapshot route with public mainnet examples."""
    async def paced(name, args=None):
        await asyncio.sleep(1)
        result = await call(session, name, args)
        print(f"PASS {name}", flush=True)
        return result["data"]

    # An early, small, immutable block with a non-coinbase transaction.
    block_hash = await paced("get_block_by_height", {"height": 170})
    block = {"block_hash": block_hash}
    txid = await paced("get_block_txid_by_index", {**block, "index": 1})
    queries = {
        "get_block_tip_hash": {}, "get_difficulty_adjustment": {}, "get_price": {},
        "get_historical_price": {"currency": "USD", "date": "2024-01-01"},
        "get_mempool_blocks_fees": {}, "get_mining_pools": {"time_period": "1w"},
        "get_mining_pool": {"slug": "foundryusa"}, "get_mining_blocks_fees": {"time_period": "1w"},
        "get_mempool_info": {}, "get_mempool_recent": {}, "get_mempool_txids": {},
        "get_blocks": {"start_height": 170}, "get_block": block, "get_block_txids": block,
        "get_block_txs": {**block, "start_index": 0}, "get_block_status": block, "get_block_header": block,
    }
    for name in ("get_address_info", "get_address_txs", "get_address_txs_chain", "get_address_txs_mempool", "get_address_utxo"):
        queries[name] = {"address": "1Q2TWHE3GMdB6BZKafqwxXtWAWgFt5Jvm3"}
    for name in ("get_tx_info", "get_tx_status", "get_tx_hex", "get_tx_outspends", "get_tx_merkleblock_proof"):
        queries[name] = {"txid": txid}
    queries["get_tx_outspend"] = {"txid": txid, "vout": 0}
    covered = {"get_block_by_height", "get_block_txid_by_index", "get_block_tip_height", "get_recommended_fees"}
    assert set(queries) | covered == EXPECTED_TOOLS - {"sample_stream"}
    for name, args in queries.items():
        await paced(name, args)
    await paced("get_blocks")  # The tip form omits the height segment.


async def main(args):
    fixture = not args.public and not args.self_hosted
    label = "offline loopback fixture" if fixture else "public backend" if args.public else "configured self-hosted backend"
    previous = None
    with backend_settings(args) as env:
        for name, connect in (("stdio", stdio_session), ("http", http_session)):
            if args.transport not in {"both", name}:
                continue
            async with connect(env) as session:
                catalog = await check_catalog(session)
                await snapshots(session, fixture)
                if previous is not None:
                    assert catalog == previous, "Transport tool schemas differ"
                elif args.all_paths:
                    await all_paths(session)
                if previous is None and args.websocket:
                    sample = await call(session, "sample_stream", {"stream": "stats", "seconds": 5, "limit": 1})
                    assert sample["continuous"] is False and len(sample["frames"]) == 1
                    print(f"PASS live bounded WebSocket sample ({label})")
                previous = catalog
                print(f"PASS {name} MCP discovery and tip/fee snapshots ({label})")
    if fixture or args.self_hosted:
        await fail_closed()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    backend = parser.add_mutually_exclusive_group()
    backend.add_argument("--public", action="store_true", help="Explicitly use the public mainnet API.")
    backend.add_argument("--self-hosted", action="store_true", help="Use the operator's SYMON_MEMPOOL_BASE_URL.")
    parser.add_argument("--transport", choices=["both", "stdio", "http"], default="both")
    parser.add_argument("--all-paths", action="store_true", help="Exercise every live snapshot path once, paced.")
    parser.add_argument("--websocket", action="store_true", help="Require one live stats frame within five seconds.")
    args = parser.parse_args()
    if (args.all_paths or args.websocket) and not (args.public or args.self_hosted):
        parser.error("--all-paths and --websocket need an explicit live backend")
    asyncio.run(main(args))
