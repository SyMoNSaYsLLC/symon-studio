import asyncio
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

DIRECTORY = Path(__file__).resolve().parent
REPOSITORY = DIRECTORY.parents[2]
CLI_MODULE = "services.connectors.workspace.symonconf"
PROTECTED_TEXT = "SYNTHETIC_SECRET=fixture-only"
README = "README.md"
EXCERPT = {"path": README, "start_line": 2, "total_lines": 2, "text": "fixture second line"}
PATH_POLICY_ERROR = "Only explicit, non-sensitive source and Markdown paths are supported."


def tool_value(result):
    assert not result.isError, result
    if result.structuredContent is not None:
        return result.structuredContent
    assert len(result.content) == 1 and result.content[0].type == "text", result
    return json.loads(result.content[0].text)


async def assert_refused(client, path, reason=None):
    result = await client.call_tool("read_approved_file", {"path": path})
    assert result.isError and PROTECTED_TEXT not in str(result), (path, result)
    if reason:
        assert reason in str(result), (path, result)


def make_junction(link, target):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        print("SKIP: Windows junction setup requires pwsh or powershell.exe")
        return False
    paths = ["'" + str(path).replace("'", "''") + "'" for path in (link, target)]
    create = f"$ErrorActionPreference = 'Stop'; $null = New-Item -ItemType Junction -Path {paths[0]} -Target {paths[1]}"
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", create], check=True, timeout=15)
    assert link.is_junction(), link
    return True


async def check_stdio(server_args, root, outside, expected_status):
    params = StdioServerParameters(command=sys.executable, args=["-I", "-B", *server_args], cwd=root.parent)
    async with asyncio.timeout(20):
        async with stdio_client(params) as (receive, send):
            async with ClientSession(receive, send) as client:
                initialized = await client.initialize()
                assert initialized.serverInfo.name == "Symon Workspace", initialized
                assert initialized.protocolVersion and initialized.capabilities.tools is not None, initialized
                tools = await client.list_tools()
                assert {tool.name for tool in tools.tools} == {
                    "workspace_status", "list_approved_files", "read_approved_file",
                }
                assert tool_value(await client.call_tool("workspace_status", {})) == expected_status
                assert tool_value(await client.call_tool("list_approved_files", {})) == {"result": [README]}
                args = {"path": README, "start_line": 2, "line_count": 1}
                assert tool_value(await client.call_tool("read_approved_file", args)) == EXCERPT

                for path in (".env", "private-key.md", "other.md", "../outside.md", str(root / README)):
                    await assert_refused(client, path)

                # Preserve the exact approved name while changing what it points to.
                readme = root / README
                readme.unlink()
                os.link(outside, readme)
                await assert_refused(client, README)
                readme.unlink()
                try:
                    readme.symlink_to(outside)
                except OSError as exc:
                    unavailable = exc.errno in {errno.EACCES, errno.EPERM, errno.ENOTSUP}
                    if not unavailable and getattr(exc, "winerror", None) != 1314:
                        raise
                    print("SKIP: creating a symbolic link is unavailable here")
                else:
                    await assert_refused(client, README)
                    readme.unlink()
                if os.name == "nt":
                    target = outside.parent / "junction target"
                    target.mkdir()
                    if make_junction(readme, target):
                        try:
                            await assert_refused(client, README, "Links and reparse points are not allowed.")
                        finally:
                            os.rmdir(readme)
    print("PASS: real MCP SDK initialization, tool schemas, approved excerpt and file refusals")


async def check_stdio_exit(server_args, cwd):
    # The public SDK stdio client yields streams. Own this second process directly
    # to observe an actual exit after EOF, without the SDK's process cleanup.
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-B", *server_args, cwd=cwd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(15):
            initialize = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "workspace-smoke", "version": "1"},
                },
            }
            process.stdin.write((json.dumps(initialize) + "\n").encode("utf-8"))
            await process.stdin.drain()
            response = await process.stdout.readline()
            assert response, (await process.stderr.read()).decode("utf-8", errors="replace")
            assert json.loads(response)["result"]["serverInfo"]["name"] == "Symon Workspace", response
            assert process.returncode is None
            process.stdin.close()
            await process.stdin.wait_closed()
            exit_code = await process.wait()
            assert exit_code == 0, (await process.stderr.read()).decode("utf-8", errors="replace")
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    print(f"PASS: owned stdio server PID {process.pid} exited with code 0 on stdin close")


def check_cli(base_args, expected_status):
    entry_points = [("Python CLI", [sys.executable, "-B", "-m", CLI_MODULE])]
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if powershell:
        entry_points.append((
            "PowerShell launcher",
            [powershell, "-NoLogo", "-NoProfile", "-File", str(REPOSITORY / "symonconf.ps1")],
        ))
    else:
        print("SKIP: PowerShell CLI checks require pwsh or powershell.exe")

    def run(entry, command, *options):
        return subprocess.run(
            [*entry, command, *base_args, *options], cwd=REPOSITORY,
            capture_output=True, encoding="utf-8", timeout=15,
        )

    for label, entry in entry_points:
        status = run(entry, "status")
        assert status.returncode == 0, (label, status.stderr)
        assert json.loads(status.stdout) == expected_status, (label, status.stdout)
        read = run(entry, "read", "--path", README, "--start-line", "2", "--line-count", "1")
        assert read.returncode == 0, (label, read.stderr)
        assert json.loads(read.stdout) == EXCERPT, (label, read.stdout)
        refused = run(entry, "read", "--path", "other.md")
        assert refused.returncode == 1 and not refused.stdout, (label, refused)
        assert "File is not approved." in refused.stderr and PROTECTED_TEXT not in refused.stderr
        print(f"PASS: {label} status, approved excerpt and unapproved file refusal")


def check_invalid_approvals(root, outside):
    # Check the path policy even when the operator explicitly approves the target.
    entries = {
        "Python CLI": [sys.executable, "-I", "-B", str(DIRECTORY / "symonconf.py"), "status"],
        "stdio launcher": [sys.executable, "-I", "-B", str(DIRECTORY / "server.py")],
    }
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if powershell:
        entries["PowerShell launcher"] = [
            powershell, "-NoLogo", "-NoProfile", "-File", str(REPOSITORY / "symonconf.ps1"), "status",
        ]
    for label, entry in entries.items():
        for path in (".env", "private-key.md", "nested/API-TOKEN.md", "../outside.md", outside.as_posix()):
            result = subprocess.run(
                [*entry, "--root", str(root), "--allow", path], cwd=root.parent,
                stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=15,
            )
            assert result.returncode == 1 and not result.stdout, (label, path, result)
            assert PATH_POLICY_ERROR in result.stderr and PROTECTED_TEXT not in result.stderr, (
                label, path, result.stderr,
            )
        print(f"PASS: {label} rejected explicit approval of secret, traversal and absolute paths")


async def check_malformed_gateway(base_args, expected_status):
    async def send_partial_response(reader, writer):
        try:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n20\r\n{}"
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    listener = await asyncio.start_server(send_partial_response, "127.0.0.1", 0)
    async with listener:
        port = listener.sockets[0].getsockname()[1]
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-I", "-B", str(DIRECTORY / "symonconf.py"), "status", *base_args,
             "--gateway-port", str(port)],
            capture_output=True, encoding="utf-8", timeout=10,
        )
    assert result.returncode == 0 and not result.stderr, result
    assert json.loads(result.stdout) == {
        **expected_status, "gateway": {"status": "unavailable", "port": port},
    }
    print("PASS: truncated loopback gateway response preserved normal workspace status")


async def smoke():
    with tempfile.TemporaryDirectory(prefix="symon-workspace-") as tmp:
        directory = Path(tmp)
        root = directory / "fixture workspace"
        root.mkdir()
        readme = root / README
        text = "fixture first line\nfixture second line"
        readme.write_text(text, encoding="utf-8")
        for name in (".env", "private-key.md", "other.md"):
            (root / name).write_text(PROTECTED_TEXT, encoding="utf-8")
        (root / "nested").mkdir()
        (root / "nested" / "API-TOKEN.md").write_text(PROTECTED_TEXT, encoding="utf-8")
        outside = directory / "outside.md"
        outside.write_text(PROTECTED_TEXT, encoding="utf-8")

        base_args = ["--root", str(root), "--allow", README]
        server_args = [str(DIRECTORY / "server.py"), *base_args]
        expected_status = {"status": "ok", "workspace": root.name, "approved_files": [README]}
        await check_stdio(server_args, root, outside, expected_status)
        readme.write_text(text, encoding="utf-8")
        await check_stdio_exit(server_args, root.parent)
        await check_malformed_gateway(base_args, expected_status)
        check_cli(base_args, expected_status)
        check_invalid_approvals(root, outside)


if __name__ == "__main__":
    asyncio.run(smoke())
