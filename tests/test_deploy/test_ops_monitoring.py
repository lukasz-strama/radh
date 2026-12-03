"""Szybkie kontrakty bezpiecznego kolektora, alarmów i odbiornika."""

import json
import os
from pathlib import Path
import stat
import subprocess

import pytest

from deploy import alert_receiver, audit_logs, collect_ops_metrics as collector, verify_runtime


def test_alert_receiver_drops_annotations_and_unapproved_labels():
    secret = "secret-token-value"
    events = alert_receiver.safe_events({
        "status": "firing",
        "alerts": [{
            "labels": {
                "alertname": "RadhHttp5xx", "severity": "critical",
                "service": "backend", "session_id": secret, "client_ip": "127.0.0.1",
            },
            "annotations": {"description": secret},
        }],
    })
    encoded = json.dumps(events)
    assert events == [{
        "status": "firing", "alertname": "RadhHttp5xx",
        "severity": "critical", "service": "backend",
    }]
    assert secret not in encoded and "session_id" not in encoded and "client_ip" not in encoded


def test_audit_rejects_canary_or_role_token_in_logs():
    audit_logs.audit(b"safe log", [b"forbidden"])
    with pytest.raises(audit_logs.AuditError, match="wykrył"):
        audit_logs.audit(b"prefix forbidden suffix", [b"forbidden"])


def test_staging_canary_pins_destination_and_requires_rejection(tmp_path, monkeypatch):
    seen = []

    class Client:
        def __init__(self, url, ca_file, staging_ip):
            seen.append((url, ca_file, staging_ip))

        def request(self, method, path, **kwargs):
            assert (method, path) == ("POST", "/api/v1/rsa/demo/keygen")
            assert 422 in kwargs["expected"] and 200 not in kwargs["expected"]
            assert kwargs["retry"] is False
            raise audit_logs.SmokeError("Nie udało się potwierdzić TLS.")

    monkeypatch.setattr(audit_logs, "Client", Client)
    ca = tmp_path / "ca.crt"
    with pytest.raises(audit_logs.AuditError, match="zaufane HTTPS"):
        audit_logs.send_canary("https://radh.test", ca, ["test"] * 8, "192.168.56.20")
    assert seen == [("https://radh.test", ca, "192.168.56.20")]


def test_collector_reports_failed_tool_without_forwarding_stderr(tmp_path, monkeypatch):
    def fail(args, **_kwargs):
        raise subprocess.CalledProcessError(9, args, stderr="syntetyczna wartość poufna")

    monkeypatch.setattr(collector.subprocess, "run", fail)
    with pytest.raises(collector.CollectionError, match=r"^Docker stats zwrócił kod 9\.$"):
        collector._run(["docker", "stats"], tmp_path)


def test_runtime_command_timeout_is_controlled(monkeypatch):
    def blocked(args, *, timeout, **_kwargs):
        assert timeout == 8
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(verify_runtime.subprocess, "run", blocked)
    with pytest.raises(verify_runtime.OpsError, match="Odczyt API przekroczyło limit czasu"):
        verify_runtime.command(["docker", "exec"], label="Odczyt API", timeout=8)


def test_host_metrics_have_only_fixed_labels(tmp_path, monkeypatch):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "stat").write_text("cpu 100 2 30 500 4 5 6 7 0 0\n", encoding="ascii")
    (proc / "meminfo").write_text(
        "MemTotal: 1024 kB\nMemAvailable: 512 kB\n", encoding="ascii",
    )
    monkeypatch.setattr(collector.os, "sysconf", lambda _name: 100)
    output = "\n".join(collector.host_metrics(proc))
    assert 'mode="idle"' in output
    assert 'kind="available"' in output
    assert "/" not in output and "127.0.0.1" not in output


def test_atomic_metrics_file_is_protected(tmp_path, monkeypatch):
    directory = tmp_path / "metrics"
    directory.mkdir()
    directory.chmod(0o2750)
    path = directory / "metrics.prom"
    content = "# HELP metric Chwilowe użycie pamięci.\nmetric 1\n"

    def forbidden(*_args):
        pytest.fail("Kolektor nie potrzebuje CAP_CHOWN przy odziedziczonej grupie.")

    monkeypatch.setattr(collector.os, "fchown", forbidden)
    collector.publish(
        path, content, uid=os.getuid(), gid=os.getgid(),
        directory_uid=os.getuid(), directory_gid=os.getgid(),
    )
    assert path.read_bytes() == content.encode("utf-8")
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


def test_container_metrics_use_project_label_and_selected_inspect_fields(tmp_path, monkeypatch):
    seen = []

    def run(argv, _repository):
        seen.append(argv)
        if argv[1] == "ps":
            return "container-id\n"
        if argv[1] == "inspect":
            return '{"Name":"/radh-staging-backend-1","Service":"backend","State":"running","Health":"healthy"}'
        return '{"Name":"radh-staging-backend-1","CPUPerc":"12.5%","MemUsage":"1MiB / 512MiB"}'

    monkeypatch.setattr(collector, "_run", run)
    metrics = collector.compose_metrics(tmp_path)
    assert seen[0] == ["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=radh-staging"]
    assert "com.docker.compose.service" in seen[1][3] and ".Config.Env" not in seen[1][3]
    assert seen[2][-1] == "radh-staging-backend-1"
    assert 'radh_container_cpu_ratio{service="backend"} 0.125' in metrics


def test_monitoring_configuration_is_private_and_retained_for_at_most_seven_days():
    root = Path(__file__).resolve().parents[2]
    compose = (root / "compose.monitoring.yaml").read_text(encoding="utf-8")
    prometheus = (root / "deploy/monitoring/prometheus.yml").read_text(encoding="utf-8")
    alerts = (root / "deploy/monitoring/alerts.yml").read_text(encoding="utf-8")
    journal = (root / "deploy/journald-radh.conf").read_text(encoding="utf-8")
    collector_unit = (root / "deploy/systemd/radh-monitoring-metrics.service").read_text(encoding="utf-8")
    assert "ports:" not in compose
    assert "docker.sock" not in compose and "/proc" not in compose
    assert "--storage.tsdb.retention.time=7d" in compose
    assert "--data.retention=168h" in compose
    assert "MaxRetentionSec=7day" in journal
    assert "SupplementaryGroups=" not in collector_unit
    assert "\nCapabilityBoundingSet=\n" in collector_unit
    assert "/internal/health/metrics" in prometheus
    assert "1209600" in alerts
    for forbidden in ("session_id", "token", "client_ip", "idempotency"):
        assert forbidden not in alerts.lower()
