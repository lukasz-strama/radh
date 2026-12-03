"""Szybkie kontrakty bezpiecznego kolektora, alarmów i odbiornika."""

import json
import os
from pathlib import Path
import stat
import subprocess

import pytest

from deploy import alert_receiver, audit_logs, collect_ops_metrics as collector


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


def test_collector_reports_failed_tool_without_forwarding_stderr(tmp_path, monkeypatch):
    def fail(args, **_kwargs):
        raise subprocess.CalledProcessError(9, args, stderr="syntetyczna wartość poufna")

    monkeypatch.setattr(collector.subprocess, "run", fail)
    with pytest.raises(collector.CollectionError, match=r"^Docker stats zwrócił kod 9\.$"):
        collector._run(["docker", "stats"], tmp_path)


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


def test_atomic_metrics_file_is_protected(tmp_path):
    directory = tmp_path / "metrics"
    directory.mkdir(mode=0o750)
    path = directory / "metrics.prom"
    content = "# HELP metric Chwilowe użycie pamięci.\nmetric 1\n"
    collector.publish(
        path, content, uid=os.getuid(), gid=os.getgid(),
        directory_uid=os.getuid(), directory_gid=os.getgid(),
    )
    assert path.read_bytes() == content.encode("utf-8")
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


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
    assert "SupplementaryGroups=10001\n" in collector_unit
    assert "\nCapabilityBoundingSet=\n" in collector_unit
    assert "/internal/health/metrics" in prometheus
    assert "1209600" in alerts
    for forbidden in ("session_id", "token", "client_ip", "idempotency"):
        assert forbidden not in alerts.lower()
