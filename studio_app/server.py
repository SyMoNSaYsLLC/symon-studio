"""Start the Studio inference gateway on 127.0.0.1 only."""
from __future__ import annotations

from runtime.config import HOST, STUDIO_PORT as PORT


def serve(app, *, port=PORT):
    from uvicorn import run

    run(
        app,
        host=HOST,
        port=port,
        workers=1,
        proxy_headers=False,
        server_header=False,
        ws="none",
        access_log=False,
        limit_concurrency=16,
        backlog=64,
        timeout_keep_alive=3,
        timeout_graceful_shutdown=65,
    )
