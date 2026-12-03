"""Operator-selected local MCP programs. Chat and the browser receive registry IDs only."""
from functools import cache
import json
import os
from pathlib import Path
import re
import sys

from mcp import StdioServerParameters

from runtime.config import ROOT

PREFIX = "stdio://symon/"
SOURCE_FILES = (
    "SOURCE-REVIEW.md", "docs/native-runtime-reference.md", "docs/windows-model-profiles.md",
    "docs/vllm-lab.md", "docs/symon-development.md", "models/cards/windows-model-profiles.md",
    "docs/model-development-evaluation.md", "docs/windows-vision.md", "scripts/training/README.md",
)


def local_file(path: Path) -> bool:
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        return False
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) == 4:  # DRIVE_REMOTE
            return False
    return path.is_file()


@cache
def programs() -> dict[str, StdioServerParameters]:
    """Read the explicitly configured inventory once. No automatic import of agent configs."""
    result = {}
    script = ROOT / "services/connectors/workspace/server.py"
    if script.is_file():
        args = ["-I", "-B", str(script), "--root", str(ROOT)]
        for name in SOURCE_FILES:
            args.extend(["--allow", name])
        result[PREFIX + "sources"] = StdioServerParameters(command=sys.executable, args=args, cwd=ROOT)

    setting = os.environ.get("SYMON_STDIO_CONFIG")
    if not setting:
        return result
    path = Path(setting)
    if not local_file(path) or path.stat().st_size > 64 * 1024:
        raise ValueError("SYMON_STDIO_CONFIG must be an absolute path to a small local JSON file.")
    try:
        entries = json.loads(path.read_text("utf-8-sig"))["mcpServers"]
    except (OSError, ValueError, TypeError, KeyError):
        raise ValueError("Invalid local MCP registry. Expected a JSON object containing mcpServers.") from None
    if not isinstance(entries, dict) or len(entries) > 32:
        raise ValueError("Configure at most 32 local MCP programs.")
    for name, entry in entries.items():
        if not re.fullmatch("[a-z][a-z0-9-]{0,47}", name) or name == "sources":
            raise ValueError("Invalid or reserved local MCP server ID.")
        if not isinstance(entry, dict) or set(entry) - {"command", "args"}:
            raise ValueError(f"Use command and args for local MCP server {name}.")
        command, args = entry.get("command"), entry.get("args", [])
        if not isinstance(command, str) or not local_file(Path(command)):
            raise ValueError(f"Select an installed executable by absolute path for {name}.")
        if os.name == "nt" and Path(command).suffix.lower() != ".exe":
            raise ValueError(f"Select a Windows executable for {name}.")
        if not isinstance(args, list) or len(args) > 128 or not all(isinstance(a, str) and "\0" not in a for a in args):
            raise ValueError(f"Use a JSON list of arguments for {name}.")
        result[PREFIX + name] = StdioServerParameters(command=command, args=args, cwd=path.parent)
    return result
