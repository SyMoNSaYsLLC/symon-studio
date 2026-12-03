"""Hosted URL policy and end-to-end, offline MCP transport checks."""

import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

CONNECTOR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CONNECTOR))

from backend import Backend, validate_hosted_url
import http_server


class TransportTests(unittest.TestCase):
    def test_connection_examples(self):
        local = json.loads((CONNECTOR / "connection-local.example.json").read_text(encoding="utf-8"))
        https = json.loads((CONNECTOR / "connection-https.example.json").read_text(encoding="utf-8"))
        self.assertEqual(local, {"transport": "stdio"})
        self.assertEqual(https, {"url": "https://symoneural.com/blockchain/mcp"})
        self.assertEqual(validate_hosted_url(https["url"]), https["url"])

    def test_hosted_url_requires_clean_https(self):
        for url in (
            "http://127.0.0.1:8768/mcp", "http://symoneural.com/blockchain/mcp",
            "https://u:p@example.org/mcp", "https://user@example.org/mcp", "https://@example.org/mcp",
            "https://example.org/mcp?token=x", "https://example.org/mcp?",
            "https://example.org/mcp#key", "https://example.org/mcp#",
            "https://example.org\\mcp", "https://example.org/ mcp",
            "https:///mcp", "wss://example.org/mcp",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_hosted_url(url)

    def test_listener_is_pinned_and_ignores_proxy_headers(self):
        backend = Backend.from_env({"SYMON_MEMPOOL_BACKEND": "public"})
        settings = http_server.http_server(backend).settings
        self.assertEqual((settings.host, settings.port, settings.streamable_http_path), ("127.0.0.1", 8768, "/mcp"))
        self.assertTrue(settings.stateless_http and settings.json_response)
        security = settings.transport_security
        self.assertTrue(security.enable_dns_rebinding_protection)
        self.assertEqual(security.allowed_hosts, ["127.0.0.1:8768"])
        self.assertEqual(security.allowed_origins, ["http://127.0.0.1:8768"])
        with patch.object(http_server.Backend, "from_env", return_value=backend), patch.object(http_server.uvicorn, "run") as run:
            http_server.main()
        self.assertEqual(run.call_args.kwargs, {
            "host": "127.0.0.1", "port": 8768, "proxy_headers": False, "access_log": False, "ws": "none",
        })

    def test_offline_mcp_clients_and_dns_rebinding_checks(self):
        process = subprocess.run(
            [sys.executable, "-B", str(CONNECTOR / "smoke.py")],
            capture_output=True, text=True, timeout=90,
        )
        self.assertEqual(process.returncode, 0, process.stderr[-2000:])
        for label in ("stdio MCP", "http MCP", "unreachable self-hosted"):
            self.assertIn(f"PASS {label}", process.stdout)


if __name__ == "__main__":
    unittest.main()
