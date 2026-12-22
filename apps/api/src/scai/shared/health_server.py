"""Tiny HTTP health endpoint for worker processes (container liveness/readiness probes)."""

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ReadinessCheck = Callable[[], bool]


def start_health_server(
    host: str, port: int, service: str, ready: ReadinessCheck | None = None
) -> ThreadingHTTPServer:
    """Serve ``GET /healthz`` and ``GET /readyz`` on a daemon thread and return the server."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/healthz":
                self._send(200, {"status": "ok", "service": service})
            elif self.path == "/readyz":
                is_ready = ready() if ready is not None else True
                self._send(
                    200 if is_ready else 503, {"status": "ready" if is_ready else "not_ready"}
                )
            else:
                self._send(404, {"status": "not_found"})

        def _send(self, status: int, body: dict[str, str]) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return  # probes are noisy; do not log them

    server = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=server.serve_forever, name="health-server", daemon=True).start()
    return server
