"""Lokalny odbiornik Alertmanagera zapisujący wyłącznie bezpieczne etykiety."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re


SAFE_LABELS = ("alertname", "severity", "service", "role")
SAFE_VALUE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def safe_events(payload: object) -> list[dict[str, str]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("alerts"), list):
        raise ValueError()
    status = payload.get("status") if payload.get("status") in {"firing", "resolved"} else "invalid"
    events = []
    for alert in payload["alerts"][:100]:
        labels = alert.get("labels", {}) if isinstance(alert, dict) else {}
        event = {"status": status}
        for key in SAFE_LABELS:
            value = labels.get(key) if isinstance(labels, dict) else None
            if isinstance(value, str) and SAFE_VALUE.fullmatch(value):
                event[key] = value
        events.append(event)
    return events


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/healthz":
            return self._reply(404)
        return self._reply(200)

    def do_POST(self):
        if self.path != "/alerts":
            return self._reply(404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65_536:
                raise ValueError()
            events = safe_events(json.loads(self.rfile.read(length)))
        except (ValueError, json.JSONDecodeError, UnicodeError):
            return self._reply(400)
        for event in events:
            print(json.dumps({"radh_alert": event}, sort_keys=True), flush=True)
        return self._reply(200)

    def _reply(self, status):
        content = b"ok\n" if status == 200 else b"error\n"
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, _format, *_arguments):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9099), Handler).serve_forever()
