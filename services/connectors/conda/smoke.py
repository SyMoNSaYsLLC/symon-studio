import asyncio
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def payload(response):
    assert not response.isError, response
    if response.structuredContent is not None:
        return response.structuredContent
    rows = [json.loads(block.text) for block in response.content if block.type == "text"]
    return rows[0] if len(rows) == 1 else rows


async def main():
    params = StdioServerParameters(
        command=sys.executable, args=["-B", str(Path(__file__).with_name("server.py").resolve())]
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {
                "environment_status", "list_installed_packages", "cuda_compiler_version",
                "search_cuda_guide", "get_cuda_guide_topic", "review_cuda_portability", "get_cuda_qualification_report"
            }
            assert all(t.annotations and t.annotations.readOnlyHint for t in tools)
            status = payload(await session.call_tool("environment_status", {}))
            print(status)
            qualification = payload(await session.call_tool("get_cuda_qualification_report", {}))
            assert qualification["kind"] == "saved_machine_evidence"
            assert qualification["report_status"] in {"available", "unavailable"}
            for check in qualification["checks"]:
                if check["status"] == "passed":
                    assert check["evidence"] and all(e["integrity"] == "matched" for e in check["evidence"])
            listing = payload(await session.call_tool("search_cuda_guide", {"query": ""}))
            assert listing["count"] == 32 and len(listing["topics"]) == 6, listing
            for group, count in (("features", 23), ("appendices", 9)):
                group_rows = payload(await session.call_tool("search_cuda_guide", {"group": group}))
                assert group_rows["count"] == count, group_rows
            for query, slug in (("cudaMallocAsync", "stream-ordered-memory-allocation"),
                                ("sm_120", "compute-capabilities"),
                                ("CUDA Graphs", "cuda-graphs")):
                hits = payload(await session.call_tool("search_cuda_guide", {"query": query}))
                assert hits["topics"][0]["topic"] == slug, hits
            result = payload(await session.call_tool("get_cuda_guide_topic", {"topic": "5.1"}))
            assert result["symon_reference"]["native_build_target"] == "sm_120", result
            assert result["topic"]["url"].startswith("https://docs.nvidia.com/"), result
            bogus = await session.call_tool("get_cuda_guide_topic", {"topic": "https://example.invalid/"})
            assert bogus.isError, bogus
            invalid = await session.call_tool("search_cuda_guide", {"limit": 13})
            assert invalid.isError, invalid
            print("32 indexed topics; search, exact lookup, and input rejection verified")
            result = payload(await session.call_tool("review_cuda_portability", {
                "source": {"gpu": "source", "compute_capability": "12.0", "vram_gib": 16},
                "target": {"gpu": "target", "compute_capability": "12.0", "vram_gib": 24},
                "workload": "inference"}))
            assert "Same reported" in result["assessment"][0]
            assert result["different_reported"][0]["field"] == "vram_gib"
            assert any(x["field"] == "driver" for x in result["unknown"])
            assert "tokens/s" in result["target_test"]
            different = payload(await session.call_tool("review_cuda_portability", {
                "source": {"gpu": "source", "compute_capability": "8.9"},
                "target": {"gpu": "target", "compute_capability": "12.0"}}))
            assert "Different reported" in different["assessment"][0]
            print("Portable comparison verified with synthetic inputs; no second GPU tested")
            if "--require-cuda" in sys.argv:
                assert status["conda_present"] and status["environment_present"] and status["nvcc_present"], status
                rows = payload(await session.call_tool("list_installed_packages", {}))
                if isinstance(rows, dict):
                    rows = rows["result"]
                assert any(r["name"] == "cuda-toolkit" and r["version"] == "13.5.0" for r in rows)
                nvcc = payload(await session.call_tool("cuda_compiler_version", {}))
                assert "release 13.5" in nvcc["nvcc_version"], nvcc
                print(f"{len(rows)} packages; CUDA compiler verified")
    print("Symon Conda MCP stdio PASS")


if __name__ == "__main__":
    asyncio.run(main())
