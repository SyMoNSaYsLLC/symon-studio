"""Inspect an operator-selected Studio workspace and read approved excerpts."""

from __future__ import annotations

import argparse
from http.client import HTTPException
import json
from pathlib import Path
import sys

if not __package__:
    # Absolute-script launch from a PowerShell or MCP client with any working directory.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.connectors.workspace.workspace import Workspace


def gateway_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("choose a loopback gateway port from 1 to 65535") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("choose a loopback gateway port from 1 to 65535")
    return port


def workspace_arguments(parser: argparse.ArgumentParser, *, status: bool = False):
    parser.add_argument("--root", required=True, type=Path, help="Workspace selected by the local operator.")
    parser.add_argument("--allow", action="append", default=[],
                        help="Exact approved relative file path, with forward slashes. Repeat to add files.")
    if status:
        parser.add_argument("--gateway-port", type=gateway_port,
                            help="Optionally check the Studio gateway at this IPv4 loopback port.")


def inspect_workspace(workspace: Workspace, port: int | None = None) -> dict:
    result = workspace.status()
    if port is None:
        return result

    from runtime.health import ProbeError, request_json

    try:
        reply = request_json(port, "/health", timeout=2)
    except (ProbeError, HTTPException):
        result["gateway"] = {"status": "unavailable", "port": port}
    else:
        if reply.get("gateway") == "symon-studio" and reply.get("status") == "ok":
            result["gateway"] = {"gateway": "symon-studio", "status": "ok", "port": port}
        else:
            result["gateway"] = {"status": "unexpected_response", "port": port}
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="symonconf", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    workspace_arguments(commands.add_parser("status", help="Show workspace status and file approvals."),
                        status=True)
    read = commands.add_parser("read", help="Read an excerpt from an approved file.")
    workspace_arguments(read)
    read.add_argument("--path", required=True, help="Exact approved relative file path.")
    read.add_argument("--start-line", type=int, default=1)
    read.add_argument("--line-count", type=int, default=30)
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.root, args.allow)
        if args.command == "status":
            result = inspect_workspace(workspace, args.gateway_port)
        else:
            result = workspace.read(args.path, args.start_line, args.line_count)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"symonconf: {exc}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
