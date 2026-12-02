# Symon Studio: local Windows test with the branded GGUF

## 1. Watch the RTX 5070 Ti

Run nvidia-smi -l 1 in a separate PowerShell window. Record the idle reading first. VRAM should rise after model load, GPU utilization should rise during generation, and VRAM should return close to idle after Studio stops.

## 2. Start the MCP servers if they are not already running

Use separate foreground PowerShell windows for the two commands below. Stop them with Ctrl+C in their respective windows. Both listeners are bound to IPv4 loopback. Do not run a second copy on the same port.

~~~powershell
& 'S:\SymonStudio\deploy\windows\cuda\start-local.ps1'
~~~

~~~powershell
& 'S:\SymonStudio\deploy\windows\kalshi\start-local.ps1'
~~~

CUDA: http://127.0.0.1:8766/mcp
Kalshi: https://127.0.0.1:8787/mcp/kalshi

The Kalshi launcher prints the public CA path for its current session. Copy only that path into the Studio launch shell below. It is trusted only for this exact Kalshi endpoint by Studio. Do not install it globally or dismiss browser certificate warnings. The loopback-only Kalshi acceptance profile tests OAuth discovery and the anonymous challenge; it cannot complete an upstream Kalshi sign-in or read.

## 3. Launch Studio with the branded artifact

~~~powershell
Set-Location 'S:\SymonStudio'
$env:SYMON_MODEL_FILE = 'S:\SymonStudio\models\symon-1.0-20b-MXFP4.gguf'
$env:SYMON_LOCAL_KALSHI_CA = Read-Host 'Paste the current Kalshi public CA path'
.\.venv\Scripts\python.exe studio.py launch
~~~

Open http://127.0.0.1:8765 once the terminal reports GPU offload. Start a new chat and send a prompt. Ctrl+C stops Studio and its owned inference process; the two separately started MCPs stop in their own windows. The launcher retains the existing user chat/settings database. No saved chats were erased during verification.

## 4. Test the UI

1. In Connectors, choose **Symon Conda / CUDA** and click **Add connector**. Enable **get_cuda_qualification_report**, then click **Test CUDA report**. Look for saved machine evidence and each check's status.
2. Choose **Symon Kalshi** and click **Add connector**. This private test profile should report **Sign-in required**. A signed-in account read is not part of this profile's verified behavior.
3. **Plugins** shows discovered and enabled tools from the same connector inventory. **Agents** shows the real local runtime status. There is no external agent execution configured.
4. A separate ready-for-user launcher under reports is the earlier baseline for the *unbranded* upstream GGUF. Use the commands above for the branded artifact.

Model evidence: S:\SymonStudio\reports\symon-1.0-20b-gguf-metadata.json and symon-1.0-20b-branded-gpu.json. The original GGUF remains in the same models folder. See the model card for required upstream notices.

<!-- repo-navigation -->
**Previous:** [repo overview](../README.md) · **Next:** [verify the first run](../tests/README.md) · [All routes](../README.md#follow-the-project)
