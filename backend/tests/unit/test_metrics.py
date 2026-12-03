"""Kontrakt metryk: stałe etykiety, agregaty i brak danych sesji."""

from app.coordinator import Lease
from app.coordinator_http import Runtime
from app.metrics import render, surface
from test_coordinator import Clock, create


def test_request_metrics_use_only_bounded_surfaces_and_status_classes():
    runtime = Runtime(role_hashes={})
    session_id = "a" * 32
    runtime.metrics.observe("GET", f"/api/v2/dh/sessions/{session_id}", 404)
    runtime.metrics.observe("TRACE", "/internal/v1/dh/sessions", 503)
    output = render(runtime)
    assert session_id not in output
    assert 'method="GET",status="4xx",surface="public_v2"' in output
    assert 'method="OTHER",status="5xx",surface="internal"' in output
    assert "token" not in output.lower() and "client_ip" not in output


def test_session_and_role_metrics_are_aggregated_without_identifiers():
    clock = Clock()
    runtime = Runtime(clock=clock, role_hashes={})
    owned = create(runtime.coordinator)
    runtime.coordinator.leases["alice"] = Lease("b" * 32, clock() + 10)
    output = render(runtime)
    assert owned.session.session_id not in output
    assert owned.session_token not in output
    assert 'radh_sessions{state="created"} 1' in output
    assert 'radh_node_online{role="alice"} 1' in output
    assert 'radh_node_online{role="bob"} 0' in output


def test_route_surface_never_returns_raw_path():
    assert surface("/api/v2/dh/sessions/secret") == "public_v2"
    assert surface("/internal/health/metrics") == "monitoring"
    assert surface("/something/with/a/value") == "other"
