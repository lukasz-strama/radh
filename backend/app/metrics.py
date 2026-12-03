"""Ograniczone metryki Prometheus bez identyfikatorów użytkowników i sekretów."""

from __future__ import annotations

from collections import Counter
from threading import Lock


SESSION_STATES = ("created", "running", "completed", "failed", "cancelled", "expired")
ROLE_NAMES = ("alice", "bob", "mallory")


def surface(path: str) -> str:
    """Zwróć jedną ze stałych klas tras; nigdy nie używaj surowej ścieżki."""

    if path == "/internal/health/metrics":
        return "monitoring"
    if path.startswith("/internal/health"):
        return "health"
    if path.startswith("/internal/"):
        return "internal"
    if path.startswith("/api/v2/"):
        return "public_v2"
    if path.startswith("/api/v1/"):
        return "demo_v1"
    return "other"


class RequestMetrics:
    """Wątkochłonne liczniki o ściśle ograniczonej liczbie etykiet."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._requests: Counter[tuple[str, str, str]] = Counter()
        self._rejected: Counter[tuple[str, str]] = Counter()

    def observe(self, method: str, path: str, status: int) -> None:
        normalized_method = method if method in {"GET", "POST", "DELETE", "PUT", "PATCH"} else "OTHER"
        status_class = f"{status // 100}xx" if 100 <= status <= 599 else "other"
        route_surface = surface(path)
        with self._lock:
            self._requests[(normalized_method, route_surface, status_class)] += 1
            if status >= 400:
                self._rejected[(route_surface, status_class)] += 1

    def snapshot(self):
        with self._lock:
            return dict(self._requests), dict(self._rejected)


def _metric(name: str, labels: dict[str, str], value: int | float) -> str:
    encoded = ",".join(f'{key}="{labels[key]}"' for key in sorted(labels))
    return f"{name}{{{encoded}}} {value}"


def render(runtime) -> str:
    requests, rejected = runtime.metrics.snapshot()
    sessions, nodes = runtime.coordinator.metrics_snapshot()
    lines = [
        "# HELP radh_http_requests_total Żądania według stałej klasy trasy i statusu.",
        "# TYPE radh_http_requests_total counter",
    ]
    for (method, route_surface, status_class), value in sorted(requests.items()):
        lines.append(_metric("radh_http_requests_total", {
            "method": method, "status": status_class, "surface": route_surface,
        }, value))
    lines.extend((
        "# HELP radh_http_rejected_requests_total Odrzucone żądania HTTP.",
        "# TYPE radh_http_rejected_requests_total counter",
    ))
    for (route_surface, status_class), value in sorted(rejected.items()):
        lines.append(_metric("radh_http_rejected_requests_total", {
            "status": status_class, "surface": route_surface,
        }, value))
    lines.extend((
        "# HELP radh_sessions Bieżąca liczba sesji według ograniczonego stanu.",
        "# TYPE radh_sessions gauge",
    ))
    for state in SESSION_STATES:
        lines.append(_metric("radh_sessions", {"state": state}, sessions.get(state, 0)))
    lines.extend((
        "# HELP radh_node_online Dostępność dzierżawy procesu roli.",
        "# TYPE radh_node_online gauge",
    ))
    for role in ROLE_NAMES:
        lines.append(_metric("radh_node_online", {"role": role}, int(nodes.get(role, False))))
    return "\n".join(lines) + "\n"
