# Web client

The Python server serves this directory directly. Open the Studio URL from the root README. No Node build is required.

The original website's `assets/symoneural.css`, both logo sizes, and both artwork files are byte-preserved copies. The chat layout uses its `cu-*` rail, turns, history and composer, plus its header and tab styles. Studio-specific layouts live in `studio.css`. Extend behavior in `studio.js`. Render user, model and tool content as text nodes.

The browser displays discovery, tool permissions and sign-in status from the backend. Keep credential persistence and MCP traffic in the backend. New views should use the same stylesheet tokens and work with keyboard and narrow viewports.

Chat keeps the branded conversation rail and the local runtime status; search filters saved conversation titles. Connectors has explicit loopback presets for Symon Conda / CUDA and Symon Kalshi; choosing a preset only fills in the endpoint. The server must be running separately. Plugins reflects the backend's discovered and enabled MCP tools. Agents shows local GPU readiness and enabled tool count, and does not claim to start any external agent. Connector credentials and execution remain server-side.

The Images view appears when Studio starts in image mode. It sends a prompt and optional uploaded PNG or JPEG to the loopback API, then previews the saved PNG. [Build and start image mode](../docs/windows-images.md)

<!-- repo-navigation -->
**Previous:** [project map](../README.md#project-map) · **Next:** [follow a message into the API](../studio_app/README.md) · [All routes](../README.md#follow-the-project)
