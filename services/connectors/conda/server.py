"""Local stdio MCP tools for the managed Symon Studio Conda toolchain."""
import json
import os
from pathlib import Path
from typing import Literal
import subprocess

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from cuda_guide import get_topic, search_topics
from cuda_portability import GPUProfile, review
from cuda_qualification import qualification_report

mcp = FastMCP("Symon Conda")
read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
checkout = Path(__file__).resolve().parents[3]
default_root = (checkout.parents[1] if checkout.parent.name.lower() == "src"
                else checkout if (checkout / "tools" / "miniforge").is_dir()
                else Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SymonStudio")
root = Path(os.environ.get("SYMON_HOME", str(default_root))).expanduser()
if not root.is_absolute() or str(root).startswith("\\\\"):
    raise ValueError("SYMON_HOME must be an absolute local directory")
root = root.resolve()
conda = root / "tools" / "miniforge" / "Scripts" / "conda.exe"
prefix = root / "envs" / "cuda-13.5"
meta = prefix / "conda-meta"


def _inside(path: Path, base: Path) -> bool:
    return os.name == "nt" and path.resolve().is_relative_to(base) and path.resolve() == path


def _nvcc() -> Path | None:
    for relative in (Path("Library/bin/nvcc.exe"), Path("bin/nvcc.exe"), Path("Scripts/nvcc.exe")):
        path = prefix / relative
        if path.is_file() and _inside(path, prefix):
            return path
    return None


@mcp.tool(annotations=read)
def environment_status() -> dict:
    """Report whether Miniforge, the fixed CUDA 13.5 environment, and nvcc are present."""
    return {
        "environment": "cuda-13.5",
        "conda_present": conda.is_file() and _inside(conda, root),
        "environment_present": (meta / "history").is_file() and _inside(meta, prefix),
        "nvcc_present": _nvcc() is not None,
    }


@mcp.tool(annotations=read)
def list_installed_packages() -> list[dict[str, str]]:
    """Read package names, versions and builds from the fixed local CUDA environment."""
    if not environment_status()["environment_present"]:
        raise RuntimeError("The managed CUDA environment is not ready.")
    rows = []
    for file in sorted(meta.glob("*.json")):
        if not _inside(file, meta) or not file.is_file() or file.stat().st_size > 2_000_000:
            continue
        record = json.loads(file.read_text(encoding="utf-8"))
        rows.append({key: str(record.get(key, "")) for key in ("name", "version", "build")})
    return rows


@mcp.tool(annotations=read)
def cuda_compiler_version() -> dict[str, str]:
    """Run the fixed nvcc executable with --version; this does not test inference."""
    exe = _nvcc()
    if exe is None:
        raise RuntimeError("nvcc is unavailable in the managed CUDA environment.")
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP") if key in os.environ}
    win = Path(env.get("SYSTEMROOT", r"C:\Windows"))
    env["PATH"] = os.pathsep.join(str(p) for p in (exe.parent, prefix / "Library" / "bin", win / "System32"))
    try:
        result = subprocess.run(
            [str(exe), "--version"], cwd=exe.parent, env=env, shell=False,
            capture_output=True, stdin=subprocess.DEVNULL, timeout=15,
            text=True, encoding="utf-8", errors="replace", check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("The managed nvcc did not return a compiler version.") from None
    return {"nvcc_version": result.stdout.strip()}


@mcp.tool(annotations=read)
def search_cuda_guide(query: str = "", group: str = "all", limit: int = 6) -> dict:
    """Search CUDA Programming Guide sections 4 and 5. Returns a curated summary and official links, not live compatibility claims."""
    return search_topics(query, group, limit)


@mcp.tool(annotations=read)
def get_cuda_guide_topic(topic: str) -> dict:
    """Look up a CUDA guide topic by indexed slug or section number and show SYMON's recorded GPU reference."""
    return get_topic(topic)


@mcp.tool(annotations=read)
def review_cuda_portability(source: GPUProfile, target: GPUProfile,
        workload: Literal["general", "inference", "custom_kernel", "build"] = "general") -> dict:
    """Compare supplied CUDA build or run profiles. Distinguish known differences, unknowns, and target tests. Never probes a target or changes anything."""
    return review(source, target, workload)


@mcp.tool(annotations=read)
def get_cuda_qualification_report() -> dict:
    """Return recorded local CUDA checks, toolchain versions and hash-checked evidence links. Never runs a test."""
    return qualification_report(root / "reports")


if __name__ == "__main__":
    mcp.run(transport="stdio")
