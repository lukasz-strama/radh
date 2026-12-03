"""Canary G19: wyślij znaczniki i potwierdź ich brak w logach całego stosu."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

if __package__:
    from .smoke import Client, SmokeError
else:
    from smoke import Client, SmokeError


SERVICES = (
    "web", "backend", "alice", "bob", "mallory", "prometheus",
    "alertmanager", "alert-receiver", "ops-metrics",
)
MAX_LOG_BYTES = 8_000_000


class AuditError(RuntimeError):
    pass


def compose(repository: Path, env_file: Path) -> list[str]:
    return [
        "docker", "compose", "--env-file", str(env_file),
        "-f", "compose.yaml", "-f", "compose.staging.yaml",
        "-f", "compose.monitoring.yaml",
    ]


def run(arguments: list[str], repository: Path, *, capture=False) -> bytes:
    try:
        result = subprocess.run(
            arguments, cwd=repository, check=True,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if capture else subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise AuditError("Nie udało się wykonać kontrolowanej próby logów.") from None
    if capture and len(result.stdout) > MAX_LOG_BYTES:
        raise AuditError("Zakres logów jest zbyt duży; zawęź okno audytu.")
    return result.stdout if capture else b""


def role_tokens(repository: Path) -> list[bytes]:
    values = []
    for role in ("alice", "bob", "mallory"):
        try:
            value = (repository / ".local" / "secrets" / role).read_bytes().strip()
        except OSError:
            raise AuditError("Nie można bezpiecznie odczytać poświadczeń do audytu.") from None
        if len(value) != 43:
            raise AuditError("Niepoprawny plik poświadczenia podczas audytu.")
        values.append(value)
    return values


def send_canary(url: str, ca_file: Path, markers: list[str], staging_ip: str | None = None) -> None:
    probe = {
        "p": markers[2], "q": markers[3], "public_exponent": markers[4],
        "alice_secret": markers[5], "bob_secret": markers[6], "K": markers[7],
    }
    if staging_ip is not None:
        try:
            Client(url, ca_file, staging_ip).request(
                "POST", "/api/v1/rsa/demo/keygen", body=probe, token=markers[0],
                key=markers[1], expected=tuple(range(400, 500)), retry=False,
            )
        except SmokeError:
            raise AuditError("Canary nie uzyskał oczekiwanego odrzucenia przez zaufane HTTPS.") from None
        return
    request = Request(
        url.rstrip("/") + "/api/v1/rsa/demo/keygen", data=json.dumps(probe).encode("ascii"), method="POST",
        headers={
            "Authorization": "Bearer " + markers[0],
            "Idempotency-Key": markers[1],
            "Content-Type": "application/json",
        },
    )
    context = ssl.create_default_context(cafile=str(ca_file))
    try:
        with urlopen(request, context=context, timeout=5):
            raise AuditError("Canary danych wrażliwych nie został kontrolowanie odrzucony.")
    except HTTPError as error:
        if not 400 <= error.code <= 499:
            raise AuditError("Canary danych wrażliwych nie został kontrolowanie odrzucony.") from None
    except OSError:
        raise AuditError("Nie można połączyć się ze stagingiem podczas canary.") from None


def trigger_5xx(command: list[str], repository: Path) -> None:
    arm = (
        "from pathlib import Path;"
        "Path('/tmp/radh-monitoring-5xx-canary').touch(mode=0o600)"
    )
    probe = (
        "import urllib.error,urllib.request;"
        "r=urllib.request.Request('http://127.0.0.1:8000/internal/health/canary-5xx',method='POST');"
        "\ntry: urllib.request.urlopen(r,timeout=2)"
        "\nexcept urllib.error.HTTPError as e: raise SystemExit(0 if e.code==503 else 1)"
        "\nraise SystemExit(1)"
    )
    run(command + ["exec", "-T", "backend", "python", "-c", arm], repository)
    run(command + ["exec", "-T", "backend", "python", "-c", probe], repository)


def audit(logs: bytes, forbidden: list[bytes]) -> None:
    if any(value and value in logs for value in forbidden):
        raise AuditError("Audyt wykrył wartość canary lub poświadczenie w logach.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Canary i audyt bezpiecznego logowania RADH.")
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--url", default="https://radh.test")
    parser.add_argument("--ca-file", type=Path, required=True)
    parser.add_argument("--staging-ip", help="Prywatny IPv4 stagingu, z weryfikacją CA i nazwy radh.test.")
    parser.add_argument("--wait-seconds", type=int, default=35)
    args = parser.parse_args()
    if not 1 <= args.wait_seconds <= 60:
        print("Czas oczekiwania musi mieścić się w zakresie 1..60 s.", file=sys.stderr)
        return 1
    repository = args.repository.resolve()
    env_file = repository / ".env.staging"
    command = compose(repository, env_file)
    # Pierwsze dwa markery mają format poświadczeń; pozostałe wskazują pola matematyczne.
    markers = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)] + [
        "RADH_CANARY_" + secrets.token_hex(12) for _ in range(6)
    ]
    try:
        forbidden = [value.encode("ascii") for value in markers] + role_tokens(repository)
        send_canary(args.url, args.ca_file, markers, args.staging_ip)
        trigger_5xx(command, repository)
        time.sleep(args.wait_seconds)
        logs = run(
            command + ["logs", "--no-color", "--since", "2m", *SERVICES],
            repository, capture=True,
        )
        audit(logs, forbidden)
    except AuditError as error:
        print(error, file=sys.stderr)
        return 1
    print("Canary zakończony: wartości poufne nie wystąpiły w logach; 5xx wygenerowano.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
