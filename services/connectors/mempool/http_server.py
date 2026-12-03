"""Serve Symon Blockchain over Streamable HTTP on the fixed Windows loopback port."""

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings

from backend import Backend
from server import create_server

HOST = "127.0.0.1"
PORT = 8768
PATH = "/mcp"


def http_server(backend):
    authority = f"{HOST}:{PORT}"
    return create_server(
        backend,
        host=HOST,
        port=PORT,
        streamable_http_path=PATH,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[authority],
            allowed_origins=[f"http://{authority}"],
        ),
    )


def main():
    server = http_server(Backend.from_env())
    uvicorn.run(
        server.streamable_http_app(), host=HOST, port=PORT,
        proxy_headers=False, access_log=False, ws="none",
    )


if __name__ == "__main__":
    main()
