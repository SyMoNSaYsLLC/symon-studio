"""Run without opening a port: python -B -m web.smoke."""
import asyncio
import json

import httpx

from .app import app


async def main():
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1:8765",
        headers={"Accept": "application/json, text/event-stream"},
    ) as client:
        async def call(method, params):
            r = await client.post("/mcp", json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
            assert r.status_code == 200, r.text
            reply = r.json()
            assert "result" in reply, reply
            return reply["result"]

        init = await call("initialize", {"protocolVersion":"2025-03-26",
            "capabilities":{},"clientInfo":{"name":"symon-no-socket-test","version":"1"}})
        assert "tools" in init["capabilities"], init
        tools = (await call("tools/list", {}))["tools"]
        assert {t["name"] for t in tools} == {
            "search_cuda_guide", "get_cuda_guide_topic", "review_cuda_portability"}
        assert all(t["annotations"]["readOnlyHint"] for t in tools)
        async def tool(name, args):
            reply = await call("tools/call", {"name":name,"arguments":args})
            assert not reply["isError"], reply
            return reply.get("structuredContent") or json.loads(reply["content"][0]["text"])
        hit = await tool("search_cuda_guide", {"query":"cudaMallocAsync"})
        assert hit["topics"][0]["topic"] == "stream-ordered-memory-allocation"
        topic = await tool("get_cuda_guide_topic", {"topic":"5.1"})
        assert set(topic) == {"topic"}
        result = await tool("review_cuda_portability", {"source":{"gpu":"one","os":"Linux"},
            "target":{"gpu":"two","os":"Windows"}})
        assert result["different_reported"][0]["field"] == "os"
        assert "no target execution" in result["evidence"]["status"]
    print("Symon web MCP ASGI PASS: 3 read-only tools, no listener")


if __name__ == "__main__":
    asyncio.run(main())
