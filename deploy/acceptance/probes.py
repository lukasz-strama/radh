"""Próby operatorskie rotacji i monitoringu na prywatnym stagingu."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from deploy import audit_logs, release, rotate_role_token as rotation
from deploy.monitoring_checks import prom_api, query, verify_monitoring, verify_web_policy, wait_for
from deploy.smoke import Client, SmokeError, run_smoke
from deploy.verify_runtime import OpsError, ROOT, ROLES, command, docker_json

CA = ROOT / ".local/tls/ca.crt"
ENV = ROOT / ".env.staging"
TIMER = "radh-monitoring-metrics.timer"
FRESH_SNAPSHOT = [sys.executable, "-m", "deploy.collect_ops_metrics", "--repository", str(ROOT)]
SLOT = ROOT / ".local/secrets"


def identity(compose):
    containers = compose.run("ps", "-q", "backend", *ROLES).splitlines()
    result = {info["Id"]: info["State"]["Pid"] for info in docker_json("inspect", *containers)}
    release.require(len(result) == 4 and all(result.values()), "Brak czterech aktywnych procesów.")
    return result


def rotate(compose, client, diagnostics):
    files = ["compose.yaml", "compose.staging.yaml", "compose.monitoring.yaml"]
    os.environ["COMPOSE_ENV_FILES"] = str(ENV)
    compose.env["COMPOSE_ENV_FILES"] = str(ENV)
    epoch, pids = release.backend_epoch(client), identity(compose)
    secrets_seen = []

    def invoke(verb, role, *args):
        compose_args = [arg for path in files for arg in ("-f", path)]
        command([sys.executable, "-m", "deploy.rotate_role_token", verb, role,
                 *compose_args, *args], label=f"Rotacja {role}, operacja {verb}")

    for role in ROLES:
        others = {peer: rotation._current_token(SLOT / peer) for peer in ROLES if peer != role}
        old = rotation._current_token(SLOT / role)
        start = int(time.time())
        invoke("rotate", role, "--grace-seconds", "25")
        previous, deadline = rotation._previous(SLOT / (role + ".previous"))
        release.require(previous == old and start < deadline <= start + 60,
                        "Niepoprawne okno przejściowe.")
        new = rotation._current_token(SLOT / role)
        release.require(new != old, "Rotacja nie zmieniła poświadczenia.")
        rotation._probe_backend(old, 400, files, ROOT)
        time.sleep(max(0, deadline - time.time()) + 0.2)
        rotation._probe_backend(old, 401, files, ROOT)
        rotation._probe_backend(new, 400, files, ROOT)
        invoke("rotate", role, "--grace-seconds", "60")
        previous, deadline = rotation._previous(SLOT / (role + ".previous"))
        release.require(previous == new, "Niepoprawny slot poprzedniego poświadczenia.")
        rotation._probe_backend(new, 400, files, ROOT)
        invoke("revoke", role)
        rotation._probe_backend(new, 401, files, ROOT)
        release.require(time.time() < deadline and rotation._previous(SLOT / (role + ".previous")) is None,
                        "Nie potwierdzono odwołania przed upływem okresu przejściowego.")
        active = rotation._current_token(SLOT / role)
        rotation._probe_backend(active, 400, files, ROOT)
        release.require(all(rotation._current_token(SLOT / peer) == value for peer, value in others.items()),
                        "Rotacja wpłynęła na inny token roli.")
        secrets_seen.extend((old, new, active, *others.values()))
        print(f"PASS {role}: rotacja, wygaśnięcie, odwołanie i izolacja.")
    release.require(identity(compose) == pids and release.backend_epoch(client) == epoch,
                    "Proces lub epoka zmieniły się podczas rotacji.")
    run_smoke(client, diagnostics)
    logs = audit_logs.run(compose.prefix + ["logs", "--since", "20m", "--no-color"], ROOT, capture=True)
    audit_logs.audit(logs, secrets_seen)
    print("PASS PID, epoch, nowe sesje i brak sprawdzanych tokenów w logach.")
    print("NOT RUN bezpośredni odczyt instance_id: kontrakt aplikacji nie udostępnia identyfikatora roli operatorowi.")


def check_journal():
    config = command(["systemd-analyze", "cat-config", "systemd/journald.conf"], label="Retencja journald")
    values = {}
    in_journal = False
    for line in config.splitlines():
        line = line.strip()
        if line.startswith("["):
            in_journal = line == "[Journal]"
        elif in_journal and "=" in line and not line.startswith(("#", ";")):
            key, value = map(str.strip, line.split("=", 1))
            values[key] = value
    expected = {"Storage": "persistent", "MaxRetentionSec": "7day", "SystemMaxUse": "512M",
                "RuntimeMaxUse": "128M", "Compress": "yes"}
    release.require(all(values.get(key) == value for key, value in expected.items()),
                    "Efektywna konfiguracja journald różni się od runbooka.")
    for path in (Path("/var/log/journal"), *Path("/var/log/journal").glob("*/*.journal*")):
        info = path.lstat()
        release.require(not path.is_symlink() and info.st_uid == 0
                        and not stat.S_IMODE(info.st_mode) & 0o002
                        and (path.is_dir() or not stat.S_IMODE(info.st_mode) & 0o007),
                        "Niepoprawne uprawnienia katalogu lub pliku journal.")
    print("PASS efektywna retencja i prawa journald.")
    print(command(["journalctl", "--disk-usage"], label="Zajętość journald").strip())


def receiver_event(compose, since, name, status, role=None):
    raw = audit_logs.run(compose.prefix + [
        "logs", "--since", since, "--timestamps", "--no-color", "--no-log-prefix", "alert-receiver",
    ], ROOT, capture=True)
    for line in raw.splitlines():
        try:
            stamp, body = line.split(maxsplit=1)
            received = datetime.fromisoformat(stamp.decode("ascii"))
            event = json.loads(body).get("radh_alert", {})
        except (ValueError, AttributeError):
            continue
        if event.get("alertname") == name and event.get("status") == status and (
            role is None or event.get("role") == role
        ):
            elapsed = (received - datetime.fromisoformat(since)).total_seconds()
            print(f"PASS odbiornik: {name} {status} {received.isoformat()}, {elapsed:.1f} s od próby.",
                  flush=True)
            return True
    return False


def monitoring(compose, address, *, faults):
    manifest = release.load_manifest(compose.version, monitoring=True, verified=True)
    ids = {service: manifest["images"][kind]["id"] for service, kind in manifest["services"].items()}
    release.require(release.audit(compose, image_ids=ids)["passed"], "Audyt pełnego stagingu nie przeszedł.")
    verify_monitoring(compose, address, CA)
    verify_web_policy(address, CA)
    check_journal()
    for args in (("check", "config", "/etc/prometheus/prometheus.yml"),
                 ("check", "rules", "/etc/prometheus/alerts.yml"),
                 ("test", "rules", "/etc/prometheus/alerts.test.yml")):
        compose.run("exec", "-T", "prometheus", "promtool", *args)
    if not faults:
        print("NOT RUN kontrolowane alarmy Alice, 5xx i TLS. Wymagają jawnego trybu faults.")
        return
    since = release.timestamp()
    try:
        compose.run("stop", "alice")
        wait_for(lambda: receiver_event(compose, since, "RadhRoleUnavailable", "firing", "alice"),
                 "alarm Alice firing", 130)
    finally:
        since = release.timestamp()
        compose.run("start", "alice")
    wait_for(lambda: receiver_event(compose, since, "RadhRoleUnavailable", "resolved", "alice"),
             "alarm Alice resolved", 130)
    print("PASS Alice firing i resolved w lokalnym odbiorniku.")

    def errors_5xx():
        return query(compose, 'radh_http_requests_total{status="5xx"}')

    # Reguła increase potrzebuje wcześniejszej próbki licznika. Nowy backend
    # wystawia tę serię dopiero po pierwszej odpowiedzi z klasy 5xx.
    if not errors_5xx():
        audit_logs.trigger_5xx(compose.prefix, ROOT)
        wait_for(errors_5xx, "pierwsza próbka 5xx", 45)
    since = release.timestamp()
    command([sys.executable, "-m", "deploy.audit_logs", "--repository", str(ROOT),
             "--ca-file", str(CA), "--staging-ip", address], label="Canary G19", show=True)
    wait_for(lambda: receiver_event(compose, since, "RadhHttp5xx", "firing"),
             "alarm 5xx", 100)
    print("PASS kontrolowany 5xx i próba bezpiecznego logowania.")
    print("NOT RUN nagłówki publicznego 5xx: canary jest dostępny wyłącznie na loopbacku backendu.")

    command(["systemctl", "is-active", "--quiet", TIMER], label="Aktywny timer kolektora")
    with TemporaryDirectory(prefix="radh-tls-check-") as directory:
        cert = str(Path(directory) / "probe.crt")
        command(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                 "-noenc", "-subj", "/CN=radh-qa.test", "-days", "1",
                 "-keyout", str(Path(directory) / "probe.key"), "-out", cert], label="Certyfikat próby")
        since = release.timestamp()
        try:
            command(["systemctl", "stop", TIMER, "radh-monitoring-metrics.service"], label="Pauza timera")
            command([*FRESH_SNAPSHOT, "--certificate", cert], label="Snapshot próbnego certyfikatu")
            wait_for(lambda: receiver_event(compose, since, "RadhTlsExpiresSoon", "firing"),
                     "alarm krótkiej ważności certyfikatu", 100)
        finally:
            try:
                command(FRESH_SNAPSHOT, label="Snapshot rzeczywistego certyfikatu")
            finally:
                command(["systemctl", "start", TIMER], label="Przywrócenie timera")
    print("PASS alarm TLS poniżej 14 dni. Ręcznie potwierdź odebranie alarmów i podpisz raport QA.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("rotation", "monitoring", "targets", "history"))
    parser.add_argument("version")
    parser.add_argument("--faults", action="store_true")
    parser.add_argument("--at", type=int)
    args = parser.parse_args()
    compose = release.Compose("staging", release.PROJECT, ENV, args.version, monitoring=True)
    _, address, diagnostics = release.stage_model(compose, args.version)
    if args.stage == "rotation":
        rotate(compose, Client("https://radh.test", CA, address), diagnostics)
    elif args.stage == "monitoring":
        monitoring(compose, address, faults=args.faults)
    elif args.stage == "targets":
        verify_monitoring(compose, address, CA)
    else:
        from urllib.parse import urlencode
        result = prom_api(compose, "/api/v1/query?" + urlencode({
            "query": 'up{job="radh-backend"}', "time": args.at,
        }))["data"]["result"]
        release.require(len(result) == 1 and result[0]["value"][1] == "1",
                        "Brak zachowanej próbki historycznej Prometheusa.")
        print("PASS zachowana próbka historyczna Prometheusa.")


if __name__ == "__main__":
    def interrupted(_signal, _frame):
        raise OpsError("Przerwano próbę operatorską.")

    signal.signal(signal.SIGTERM, interrupted)
    try:
        main()
    except (OpsError, SmokeError, rotation.RotationError, audit_logs.AuditError) as error:
        raise SystemExit(f"FAIL: {error}") from None
    except (OSError, KeyError, TypeError, ValueError):
        raise SystemExit("FAIL: niepoprawne dane próby operatorskiej.") from None
