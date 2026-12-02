"""Read-only Symon Studio health gateway for direct loopback clients."""

import argparse
import json
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer

from runtime.config import ALIAS, HOST
from runtime.health import ProbeError, request_json

GATEWAY_PORT = 8792


class GatewayServer(HTTPServer):
    def __init__(self, server_address, *args, studio_port=None, **kwargs):
        if server_address[0] != HOST:
            raise ValueError("Symon Studio only binds to 127.0.0.1.")
        if studio_port == server_address[1]:
            raise ValueError("Studio and the gateway must use different ports.")
        self.studio_port = studio_port
        super().__init__(server_address, *args, **kwargs)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            # Windows address reuse can let a second listener claim the same port.
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(2)
        return conn, address


class GatewayHandler(BaseHTTPRequestHandler):
    def log_message(self, _format, *args):
        # Don't persist caller headers, paths, or request text.
        pass

    def reply(self, status, value, *, allow=None):
        data = (json.dumps(value, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            self.send_response_only(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            if allow:
                self.send_header("Allow", allow)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        self.close_connection = True

    def send_error(self, code, message=None, explain=None):
        # Don't echo arbitrary method tokens, malformed request lines, or headers.
        if code == HTTPStatus.NOT_IMPLEMENTED:
            self.reply(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method_not_allowed"}, allow="GET")
        else:
            self.reply(code, {"error": "invalid_request"})

    def do_GET(self):
        host = f"{HOST}:{self.server.server_port}"
        if (self.headers.get_all("Host") != [host] or "Origin" in self.headers
                or "cross-site" in self.headers.get_all("Sec-Fetch-Site", [])):
            self.reply(HTTPStatus.FORBIDDEN, {"error": "local_direct_requests_only"})
            return
        if (any(name in self.headers for name in ("Authorization", "Proxy-Authorization", "Cookie",
                                                   "Transfer-Encoding"))
                or self.headers.get_all("Content-Length") not in (None, ["0"])):
            self.reply(HTTPStatus.BAD_REQUEST, {"error": "credentials_and_bodies_not_accepted"})
            return
        # BaseHTTPRequestHandler can normalize a target starting with two slashes.
        request_target = self.requestline.split()[1]
        if request_target == self.path == "/health":
            self.health()
        else:
            self.reply(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def health(self):
        report = {"gateway": "symon-studio", "status": "ok"}
        if self.server.studio_port is None:
            self.reply(HTTPStatus.OK, report)
            return
        try:
            studio = request_json(self.server.studio_port, "/health", timeout=1)
        except ProbeError:
            studio = {}
        if studio.get("status") == "ready" and studio.get("model") == ALIAS:
            report["backend"] = {"status": studio["status"], "model": studio["model"]}
            self.reply(HTTPStatus.OK, report)
            return
        report.update(status="degraded", backend={"status": "unavailable"})
        self.reply(HTTPStatus.SERVICE_UNAVAILABLE, report)


def parse_port(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("choose a port between 1 and 65535")
    return port


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=parse_port, default=GATEWAY_PORT)
    parser.add_argument("--studio-port", type=parse_port, help="probe the local Studio backend when serving /health")
    args = parser.parse_args(argv)
    if args.port == args.studio_port:
        parser.error("--studio-port must differ from --port")
    try:
        with GatewayServer((HOST, args.port), GatewayHandler, studio_port=args.studio_port) as server:
            print(f"Symon Studio health gateway: http://{HOST}:{args.port}/health", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        parser.exit(1, f"Unable to start the loopback gateway: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
