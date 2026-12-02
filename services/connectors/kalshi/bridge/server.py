"""Production ASGI entry point for the single per-user Kalshi connector."""

from bridge.oauth_server import from_env

__all__ = ["from_env"]
