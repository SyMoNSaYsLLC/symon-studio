"""Read the host's saved CUDA qualification report over loopback Streamable HTTP."""
import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from server import get_cuda_qualification_report, read

HOST = "127.0.0.1"
PORT = 8766


def main():
    server = FastMCP(
        "Symon CUDA qualification",
        host=HOST,
        port=PORT,
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[f"{HOST}:{PORT}"],
            allowed_origins=[f"http://{HOST}:*"],
        ),
    )
    server.add_tool(get_cuda_qualification_report, annotations=read)
    uvicorn.run(
        server.streamable_http_app(), host=HOST, port=PORT,
        proxy_headers=False, access_log=False, ws="none",
    )


if __name__ == "__main__":
    main()
