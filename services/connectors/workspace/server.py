"""Local MCP adapter for the operator-selected symonconf workspace."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.connectors.workspace.symonconf import inspect_workspace, workspace_arguments
from services.connectors.workspace.workspace import Workspace


def make_server(workspace: Workspace, gateway_port: int | None = None):
    server = FastMCP("Symon Workspace")
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=read)
    def workspace_status() -> dict:
        """Show status for the operator-selected workspace and its approved paths."""
        return inspect_workspace(workspace, gateway_port)

    @server.tool(annotations=read)
    def list_approved_files() -> list[str]:
        """List source files explicitly selected by the local operator."""
        return workspace.list_approved_files()

    @server.tool(annotations=read)
    def read_approved_file(path: str, start_line: int = 1, line_count: int = 30) -> dict:
        """Read a bounded UTF-8 excerpt from one explicitly approved file."""
        return workspace.read(path, start_line, line_count)

    return server


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    workspace_arguments(cli, status=True)
    args = cli.parse_args()
    try:
        workspace = Workspace(args.root, args.allow)
    except (OSError, ValueError) as exc:
        cli.exit(1, f"symonconf stdio: {exc}\n")
    make_server(workspace, args.gateway_port).run(transport="stdio")


if __name__ == "__main__":
    main()
