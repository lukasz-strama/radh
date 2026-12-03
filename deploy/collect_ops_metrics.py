"""Zbiera agregaty hosta i Compose do pliku textfile bez sekretów i dynamicznych etykiet."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time


SERVICES = (
    "backend", "alice", "bob", "mallory", "web", "prometheus",
    "alertmanager", "alert-receiver", "ops-metrics",
)
CPU_LIMITS = {
    "backend": 1.0, "alice": 0.5, "bob": 0.5, "mallory": 0.5, "web": 0.5,
    "prometheus": 0.5, "alertmanager": 0.2, "alert-receiver": 0.2, "ops-metrics": 0.2,
}
CPU_MODES = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
SIZE_UNITS = {
    "B": 1, "kB": 1000, "KB": 1000, "KiB": 1024,
    "MB": 1000 ** 2, "MiB": 1024 ** 2,
    "GB": 1000 ** 3, "GiB": 1024 ** 3,
}


class CollectionError(RuntimeError):
    pass


def _run(arguments: list[str], repository: Path) -> str:
    tool = {
        ("docker", "ps"): "Docker ps",
        ("docker", "inspect"): "Docker inspect",
        ("docker", "stats"): "Docker stats",
        ("openssl", "x509"): "OpenSSL",
    }.get(tuple(arguments[:2]), "Narzędzie operacyjne")
    try:
        result = subprocess.run(
            arguments, cwd=repository, check=True, capture_output=True,
            text=True, timeout=20,
        )
    except subprocess.CalledProcessError as error:
        raise CollectionError(f"{tool} zwrócił kod {error.returncode}.") from None
    except subprocess.TimeoutExpired:
        raise CollectionError(f"{tool} przekroczył limit czasu.") from None
    except OSError as error:
        raise CollectionError(f"{tool}: błąd systemowy {error.errno}.") from None
    if len(result.stdout) > 2_000_000:
        raise CollectionError("Odpowiedź narzędzia operacyjnego jest zbyt duża.")
    return result.stdout


def _json_rows(raw: str) -> list[dict]:
    raw = raw.strip()
    if not raw:
        return []
    try:
        value = json.loads(raw)
        return value if isinstance(value, list) else [value]
    except json.JSONDecodeError:
        try:
            return [json.loads(line) for line in raw.splitlines() if line.strip()]
        except json.JSONDecodeError:
            raise CollectionError("Niepoprawny format odpowiedzi Docker Compose.") from None


def _percent(value: str) -> float:
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)%\s*", value or "")
    if match is None:
        raise CollectionError("Niepoprawny format użycia zasobów.")
    return float(match[1]) / 100.0


def _bytes(value: str) -> float:
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*", value or "")
    if match is None or match[2] not in SIZE_UNITS:
        raise CollectionError("Niepoprawny format rozmiaru zasobu.")
    return float(match[1]) * SIZE_UNITS[match[2]]


def _metric(name: str, value: int | float, **labels: str) -> str:
    if labels:
        encoded = ",".join(f'{key}="{labels[key]}"' for key in sorted(labels))
        return f"{name}{{{encoded}}} {value}"
    return f"{name} {value}"


def host_metrics(proc: Path = Path("/proc")) -> list[str]:
    cpu = (proc / "stat").read_text(encoding="ascii").splitlines()[0].split()
    if cpu[0] != "cpu" or len(cpu) < len(CPU_MODES) + 1:
        raise CollectionError("Nie można odczytać liczników CPU hosta.")
    ticks = os.sysconf("SC_CLK_TCK")
    lines = [
        "# HELP radh_host_cpu_seconds_total Czas CPU hosta według stałego trybu.",
        "# TYPE radh_host_cpu_seconds_total counter",
    ]
    for mode, value in zip(CPU_MODES, cpu[1:1 + len(CPU_MODES)], strict=True):
        lines.append(_metric("radh_host_cpu_seconds_total", int(value) / ticks, mode=mode))
    memory = {}
    for line in (proc / "meminfo").read_text(encoding="ascii").splitlines():
        name, _, raw = line.partition(":")
        if name in {"MemTotal", "MemAvailable"}:
            memory[name] = _bytes(raw)
    if set(memory) != {"MemTotal", "MemAvailable"}:
        raise CollectionError("Nie można odczytać pamięci hosta.")
    lines.extend((
        "# HELP radh_host_memory_bytes Pamięć hosta.",
        "# TYPE radh_host_memory_bytes gauge",
        _metric("radh_host_memory_bytes", memory["MemTotal"], kind="total"),
        _metric("radh_host_memory_bytes", memory["MemAvailable"], kind="available"),
    ))
    return lines


def tls_expiry(certificate: Path, repository: Path) -> float:
    output = _run([
        "openssl", "x509", "-in", str(certificate), "-noout", "-enddate",
    ], repository).strip()
    if not output.startswith("notAfter="):
        raise CollectionError("Nie można odczytać ważności certyfikatu.")
    try:
        expiry = datetime.strptime(output.removeprefix("notAfter="), "%b %d %H:%M:%S %Y %Z")
    except ValueError:
        raise CollectionError("Niepoprawna data ważności certyfikatu.") from None
    return expiry.replace(tzinfo=timezone.utc).timestamp()


def compose_metrics(repository: Path) -> list[str]:
    # Jednostka nie potrzebuje wtyczki Compose ani dostępu do pliku środowiska.
    ids = _run(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=radh-staging"],
               repository).split()
    fields = ('{"Name":{{json .Name}},"Service":{{json (index .Config.Labels "com.docker.compose.service")}},'
              '"State":{{json .State.Status}},"Health":{{if .State.Health}}{{json .State.Health.Status}}'
              '{{else}}""{{end}}}')
    rows = _json_rows(_run(["docker", "inspect", "--format", fields, *ids], repository)) if ids else []
    by_service = {
        row.get("Service"): row for row in rows if row.get("Service") in SERVICES
    }
    names = [
        row["Name"].removeprefix("/") for row in by_service.values()
        if row.get("Name") and str(row.get("State", "")).lower() == "running"
    ]
    stats = {}
    if names:
        for row in _json_rows(_run([
            "docker", "stats", "--no-stream", "--format", "{{json .}}", *names,
        ], repository)):
            if row.get("Name"):
                stats[row["Name"]] = row
    lines = [
        "# HELP radh_container_running Stan procesu kontenera Compose.",
        "# TYPE radh_container_running gauge",
        "# HELP radh_container_healthy Stan healthcheck kontenera Compose.",
        "# TYPE radh_container_healthy gauge",
        "# HELP radh_container_cpu_ratio Chwilowe użycie CPU kontenera względem jednego rdzenia.",
        "# TYPE radh_container_cpu_ratio gauge",
        "# HELP radh_container_cpu_limit_cores Limit CPU kontenera w rdzeniach.",
        "# TYPE radh_container_cpu_limit_cores gauge",
        "# HELP radh_container_memory_bytes Pamięć kontenera.",
        "# TYPE radh_container_memory_bytes gauge",
    ]
    for service in SERVICES:
        row = by_service.get(service, {})
        running = str(row.get("State", "")).lower() == "running"
        health = str(row.get("Health", "")).lower()
        lines.append(_metric("radh_container_running", int(running), service=service))
        lines.append(_metric("radh_container_healthy", int(health in {"", "healthy"} and running), service=service))
        lines.append(_metric("radh_container_cpu_limit_cores", CPU_LIMITS[service], service=service))
        usage = stats.get((row.get("Name") or "").removeprefix("/"), {})
        if usage:
            memory_parts = str(usage.get("MemUsage", "")).split("/")
            if len(memory_parts) != 2:
                raise CollectionError("Niepoprawna informacja o pamięci kontenera.")
            lines.append(_metric("radh_container_cpu_ratio", _percent(usage.get("CPUPerc", "")), service=service))
            lines.append(_metric("radh_container_memory_bytes", _bytes(memory_parts[0]), kind="usage", service=service))
            lines.append(_metric("radh_container_memory_bytes", _bytes(memory_parts[1]), kind="limit", service=service))
    return lines


def collect(repository: Path, certificate: Path, log_root: Path) -> str:
    filesystem = os.statvfs(log_root)
    lines = host_metrics()
    lines.extend((
        "# HELP radh_log_filesystem_bytes Miejsce systemu plików przechowującego logi kontenerów.",
        "# TYPE radh_log_filesystem_bytes gauge",
        _metric("radh_log_filesystem_bytes", filesystem.f_blocks * filesystem.f_frsize, kind="total"),
        _metric("radh_log_filesystem_bytes", filesystem.f_bavail * filesystem.f_frsize, kind="available"),
        "# HELP radh_tls_certificate_expiry_timestamp_seconds Data wygaśnięcia certyfikatu stagingu.",
        "# TYPE radh_tls_certificate_expiry_timestamp_seconds gauge",
        _metric("radh_tls_certificate_expiry_timestamp_seconds", tls_expiry(certificate, repository)),
    ))
    lines.extend(compose_metrics(repository))
    lines.extend((
        "# HELP radh_ops_metrics_generated_timestamp_seconds Czas ostatniego pełnego zebrania metryk.",
        "# TYPE radh_ops_metrics_generated_timestamp_seconds gauge",
        _metric("radh_ops_metrics_generated_timestamp_seconds", int(time.time())),
    ))
    return "\n".join(lines) + "\n"


def publish(
    path: Path, content: str, *, uid: int = 0, gid: int = 10001,
    directory_uid: int = 0, directory_gid: int = 10001,
) -> None:
    directory = path.parent
    info = directory.lstat()
    if (not stat.S_ISDIR(info.st_mode) or directory.is_symlink()
            or stat.S_IMODE(info.st_mode) not in (0o750, 0o2750)
            or (info.st_uid, info.st_gid) != (directory_uid, directory_gid)):
        raise CollectionError("Katalog metryk wymaga root:10001, trybu 2750 lub 0750 i nie może być dowiązaniem.")
    with NamedTemporaryFile("w", encoding="utf-8", dir=directory, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(content)
            pending.flush()
            os.fsync(pending.fileno())
            current = os.fstat(pending.fileno())
            if (current.st_uid, current.st_gid) != (uid, gid):
                os.fchown(pending.fileno(), uid, gid)
            os.fchmod(pending.fileno(), 0o640)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Zbierz bezpieczne metryki stagingu RADH.")
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("/var/lib/radh-monitoring/metrics.prom"))
    parser.add_argument("--certificate", type=Path)
    parser.add_argument("--log-root", type=Path, default=Path("/var/log/journal"))
    args = parser.parse_args()
    if os.geteuid() != 0:
        print("Kolektor hosta wymaga konta root.", file=sys.stderr)
        return 1
    repository = args.repository.resolve()
    certificate = args.certificate or repository / ".local/tls/server/server.pem"
    try:
        publish(args.output, collect(repository, certificate, args.log_root))
    except CollectionError as error:
        print(f"FAIL: kolektor metryk: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"FAIL: kolektor metryk: błąd odczytu lub zapisu (errno {error.errno}).", file=sys.stderr)
        return 1
    except UnicodeError:
        print("FAIL: kolektor metryk: niepoprawne kodowanie.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
