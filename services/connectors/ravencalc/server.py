"""Reference MCP server: one bounded, read-only RavenCalc tool."""
import argparse
import os

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from typing import Annotated

HOST = "127.0.0.1"
PORT = 8767
UPSTREAM = "http://127.0.0.1:8000/api/compute"


class Derivative(BaseModel):
    result: str
    latex: str | None = None
    steps: list[str] = Field(default_factory=list)


async def differentiate(
    expression: Annotated[str, Field(min_length=1, max_length=512)],
    variable: Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9]{0,15}$")] = "x",
) -> Derivative:
    """Find a first derivative with RavenCalc. Returns the result and available steps."""
    key = os.environ.get("RAVENCALC_API_KEY", "")
    if not key:
        raise ValueError("Set RAVENCALC_API_KEY in the RavenCalc MCP process.")
    payload = {"operation": "differentiate", "expression": expression, "wrt": variable,
               "variables": [variable], "n": 1, "show_steps": True}
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
            async with client.stream("POST", UPSTREAM, json=payload,
                                     headers={"X-API-KEY": key}) as response:
                if response.status_code in (401, 403):
                    raise ValueError("RavenCalc rejected the API key.")
                if response.status_code != 200:
                    raise ValueError(f"RavenCalc returned HTTP {response.status_code}.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 32768:
                        raise ValueError("RavenCalc returned an oversized response.")
    except httpx.HTTPError:
        raise ValueError("RavenCalc is unavailable at 127.0.0.1:8000.") from None
    import json
    try:
        data = json.loads(body)
        if not isinstance(data, dict) or data.get("ok") is not True:
            raise ValueError
        return Derivative(result=data["result"], latex=data.get("latex"),
                          steps=data.get("steps") or [])
    except (ValueError, KeyError, TypeError):
        raise ValueError("RavenCalc did not return a valid derivative.") from None


def build():
    server = FastMCP(
        "Symon RavenCalc", host=HOST, port=PORT, stateless_http=True,
        json_response=True, streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[f"{HOST}:{PORT}"],
            allowed_origins=[f"http://{HOST}:{PORT}"],
        ),
    )
    server.add_tool(differentiate, name="ravencalc_differentiate", annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    args = parser.parse_args()
    server = build()
    if args.transport == "stdio":
        server.run(transport="stdio")
    else:
        uvicorn.run(server.streamable_http_app(), host=HOST, port=PORT,
                    proxy_headers=False, access_log=False, ws="none")


if __name__ == "__main__":
    main()
