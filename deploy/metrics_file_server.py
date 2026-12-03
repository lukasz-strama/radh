"""Minimalny, niepubliczny serwer ostatniego snapshotu metryk hosta."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


METRICS = Path("/var/lib/radh-monitoring/metrics.prom")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/healthz":
            return self._reply(200, b"ok\n", "text/plain")
        if self.path != "/metrics":
            return self._reply(404, b"not found\n", "text/plain")
        try:
            content = METRICS.read_bytes()
            if len(content) > 512_000:
                raise OSError()
        except OSError:
            return self._reply(503, b"metrics unavailable\n", "text/plain")
        return self._reply(200, content, "text/plain; version=0.0.4; charset=utf-8")

    def _reply(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, _format, *_arguments):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9108), Handler).serve_forever()
