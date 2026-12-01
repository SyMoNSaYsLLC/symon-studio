# Web client

The Python server serves this directory directly. Open the Studio URL from the root README. No Node build is required.

The original website's `assets/symoneural.css`, both logo sizes, and both artwork files are byte-preserved copies. The chat layout uses its `cu-*` rail, turns, history and composer, plus its header and tab styles. Studio-specific layouts live in `studio.css`. Extend behavior in `studio.js`. Render user, model and tool content as text nodes.

The browser displays discovery, tool permissions and sign-in status from the backend. Keep credential persistence and MCP traffic in the backend. New views should use the same stylesheet tokens and work with keyboard and narrow viewports.
