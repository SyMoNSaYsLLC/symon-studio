"""Web-development adapter. Importable ASGI app; no listener is started here."""
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from cuda_guide import get_topic, search_topics
from cuda_portability import GPUProfile, review

read = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                       idempotentHint=True, openWorldHint=False)


def create_app():
    server = FastMCP("Symon Build Reference", stateless_http=True, json_response=True)

    @server.tool(annotations=read)
    def search_cuda_guide(query: str = "", group: str = "all", limit: int = 6) -> dict:
        """Search the indexed NVIDIA CUDA Programming Guide topics and get official references."""
        return search_topics(query, group, limit)

    @server.tool(annotations=read)
    def get_cuda_guide_topic(topic: str) -> dict:
        """Return a CUDA guide entry by section number or slug."""
        return {"topic": get_topic(topic)["topic"]}

    @server.tool(annotations=read)
    def review_cuda_portability(source: GPUProfile, target: GPUProfile,
            workload: Literal["general", "inference", "custom_kernel", "build"] = "general") -> dict:
        """Compare supplied facts and suggest target verification without querying a device."""
        return review(source, target, workload)

    return server.streamable_http_app()


app = create_app()
