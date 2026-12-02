# Studio application

`server.py` runs the single-worker loopback Uvicorn configuration adapted from the Studio bundle. `api.py` enforces the peer, host, origin and JSON request boundaries. Add local routes through `create_app`. Keep access logs disabled and error responses free of request bodies.

`chat.py` streams model deltas, assembles fragmented function calls, dispatches through the connector client, supplies tool-role messages to the model, and streams the final answer. It allows four tool rounds, then requests a final answer without tools. Extend the event contract with matching handling in `web/studio.js`.

`store.py` owns SQLite. A completed turn and its tool statuses are committed together. Interrupted or failed generations do not create a completed turn. A remote tool may already have executed before a disconnect. Use schema migrations for future storage changes.

`images.py` attaches the opt-in image routes when launched with `studio.py launch-images`. It accepts bounded image bytes, validates the pinned local checkpoint, and invokes one CUDA runtime child per job. Outputs are stored separately from the conversation database. [Windows image setup and acceptance](../docs/windows-images.md)

<!-- repo-navigation -->
**Previous:** [browser UI](../web/README.md) · **Next:** [follow inference into the runtime](../runtime/README.md) · [All routes](../README.md#follow-the-project)
