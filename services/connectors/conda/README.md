# Symon Conda MCP

Local stdio MCP for the CUDA 13.5 Conda environment on SYMON. Inspired by Anaconda MCP; original implementation, not the Anaconda beta or public Kalshi connector.

- environment_status: managed environment readiness.
- list_installed_packages: name, version, build from the fixed environment.
- cuda_compiler_version: the fixed nvcc executable's version.

No remote listener, arbitrary commands, package installs, environment changes, or credential access. Use Studio's existing Python with its pinned mcp package. The server does not activate Conda or change your shell.

PowerShell smoke test:

    & 'S:\SymonStudio\.venv\Scripts\python.exe' -B 'S:\SymonStudio\services\connectors\conda\smoke.py' --require-cuda

For a local stdio MCP client, set command to the same Python and args to -B and the absolute path to server.py. This does not modify any client automatically.

Claude Desktop is optional. To use it, copy the `symon-conda` entry from the [example configuration](claude_desktop_config.example.json) into your `mcpServers` object. Replace both occurrences of `C:/path/to/symon-studio` with your checkout's absolute path, including the drive letter. Use forward slashes as shown, even if the path contains spaces.

## CUDA Programming Guide lookup

The index covers the 23 features and 9 technical appendices supplied from the [NVIDIA CUDA Programming Guide](https://docs.nvidia.com/cuda/cuda-programming-guide/). The MCP returns original short summaries and official links. It works offline and does not fetch, cache, or republish entire pages.

| Tool | Example input | Result |
|---|---|---|
| search_cuda_guide | query: cudaMallocAsync | Ranked topics with links and when to use them |
| search_cuda_guide | group: appendices, limit: 9 | Browse the nine appendices |
| get_cuda_guide_topic | topic: 5.1 or compute-capabilities | Exact topic plus SYMON's recorded RTX 5070 Ti, CC 12.0, and sm_120 build target |

In your MCP-enabled client: “Use Symon Conda to find the CUDA guide for stream-ordered allocation. Cite NVIDIA and tell me which prerequisites I need to check on Windows.”

The recorded profile is not a live GPU probe. Tool results do not assert every CUDA feature is supported on this GPU, driver, or OS. For current environment status or compiler version, use the original tools. No installer, client config, or Studio repo was changed.

## Build-portability review

Call `review_cuda_portability` with any two NVIDIA GPU/host profiles and optional workload: general, inference, build, or custom_kernel. Supply facts from official documentation or test output; leave unknowns unset. It separates matching properties, differences, and missing evidence, then proposes the smallest useful target check. A supported architecture is not proven runtime or performance parity.

Codex: “Use Symon Conda to review what could break moving this build to another machine. Ask only for the missing facts that affect the answer. Cite the guide and separate verified results from expectations.”

For Symon’s local workflow, use stdio on each machine. The model stays local; this MCP needs no listener, inbound port, or tunnel. Share a local installation package if the recipient wants to run it themselves. Remote hosting is a separate decision, not required or enabled by this configuration.

## Local CUDA qualification

Call `get_cuda_qualification_report` with `{}` to see the build machine, GPU, driver, toolkit version and outcome of each recorded check. Each result links to the saved local evidence and includes its SHA-256. The tool reads files only. The links under `nvidia_documentation` explain the tools and do not confer a passing result.

Install the sources at `<root>/tools/symon-conda-mcp`. The tool reads `<root>/reports/cuda-qualification.json` and verifies the named evidence files below the same reports directory. A new machine initially reports `unavailable`. A missing or altered receipt produces `unverified` for its check. Large profiler captures belong alongside a small receipt describing their command, measurement and hash. The machine report is available over stdio and through the optional local acceptance endpoint.

### Loopback Streamable HTTP

Start the qualification endpoint in a spare PowerShell window. It binds to the IPv4 loopback interface and exposes the same read-only report. Calling it reads and checks the current evidence index. The separate reference adapter in `web/` retains its original tool list.

```powershell
& 'S:\SymonStudio\.venv\Scripts\python.exe' -B 'S:\SymonStudio\services\connectors\conda\local_http.py'
```

Send a Streamable HTTP request to `http://127.0.0.1:8766/mcp` with the official MCP Inspector. Use Ctrl+C in the adapter window to stop it.

```powershell
& 'S:\SymonStudio\tools\mcp-inspector-local\node_modules\.bin\mcp-inspector.cmd' --cli --transport http --server-url 'http://127.0.0.1:8766/mcp' --method tools/call --tool-name get_cuda_qualification_report --format json
```


Repository layout: this directory is the canonical MCP source. Existing installations under tools remain compatible until reconfigured. Windows launchers live under deploy; reports and installed Conda environments stay outside Git.
