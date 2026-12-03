"""Ograniczone czasowo odczyty lokalnego monitoringu stagingu."""

import json
import time
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from deploy.smoke import Client, NoRedirect, StagingHTTPSHandler
from deploy.verify_runtime import OpsError, command

JOBS = {"radh-backend", "radh-ops", "prometheus", "alertmanager"}
SERIES = ("radh_http_requests_total", "radh_sessions", "radh_node_online",
          "radh_host_memory_bytes", "radh_container_running", "radh_tls_certificate_expiry_timestamp_seconds")


def monitor_container(compose, service):
    ids = command(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={compose.project}",
                   "--filter", f"label=com.docker.compose.service={service}"],
                  label=f"Kontener {service}", timeout=5).splitlines()
    if len(ids) != 1:
        raise OpsError(f"Nie znaleziono dokładnie jednego kontenera {service}.")
    return ids[0]


def prom_api(compose, path, *, service="prometheus", container=None, timeout=10):
    port = 9090 if service == "prometheus" else 9093
    container = container or monitor_container(compose, service)
    return json.loads(command(["docker", "exec", container, "wget", "-T", "4", "-qO-",
                               f"http://127.0.0.1:{port}{path}"],
                              label=f"Odczyt API {service}", timeout=timeout))


def wait_for(check, description, seconds=100):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except OpsError:
            pass
        time.sleep(max(0, min(2, deadline - time.monotonic())))
    raise OpsError(f"Przekroczono czas kontroli: {description}.")


def query(compose, expression):
    data = prom_api(compose, "/api/v1/query?" + urlencode({"query": expression}))
    return data["data"]["result"]


def verify_monitoring(compose, address, ca_file):
    client = Client("https://radh.test", ca_file, address)
    client.request("GET", "/internal/health/metrics", expected=(403,))
    client.request("GET", "/metrics", expected=(403,))
    client.request("GET", "/api/v1/targets", expected=(404,))

    pending = "odpytywanie Prometheusa"
    container = monitor_container(compose, "prometheus")
    deadline = time.monotonic() + 100

    def api(path):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise OpsError("Skończył się czas sprawdzania Prometheusa.")
        return prom_api(compose, path, container=container, timeout=min(8, remaining))

    def targets_and_series():
        nonlocal pending
        pending = "odczyt celów Prometheusa"
        rows = api("/api/v1/targets")["data"]["activeTargets"]
        jobs = {row["labels"]["job"] for row in rows if row["health"] == "up"}
        if len(rows) != len(JOBS) or jobs != JOBS:
            absent = ", ".join(sorted(JOBS - jobs))
            pending = f"cele Prometheusa bez stanu up: {absent}" if absent else "nieoczekiwana liczba celów"
            return False
        pending = "odczyt serii Prometheusa"
        expression = '{__name__=~"' + "|".join(SERIES) + '"}'
        series = api("/api/v1/query?" + urlencode({"query": expression}))["data"]["result"]
        absent = sorted(set(SERIES) - {item["metric"].get("__name__") for item in series})
        if absent:
            pending = "brak serii: " + ", ".join(absent)
            return False
        pending = "odczyt świeżości snapshotu"
        result = api("/api/v1/query?" + urlencode({
            "query": "time() - radh_ops_metrics_generated_timestamp_seconds < 60",
        }))["data"]["result"]
        if not result:
            pending = "snapshot kolektora starszy niż 60 sekund lub nieodczytany"
        return bool(result)

    print("Sprawdzam cele Prometheusa, serie i świeżość metryk (do 100 s).", flush=True)
    try:
        wait_for(targets_and_series, "cele, serie i świeżość metryk")
    except OpsError as error:
        raise OpsError(f"{error} Ostatni wynik: {pending}.") from None
    print("PASS monitoring: prywatny dostęp, cztery cele, metryki backendu i zasobów.")


def verify_web_policy(address, ca_file):
    client = Client("https://radh.test", ca_file, address)
    responses = [client.request("GET", path, expected=(status,))[2] for path, status in (
        ("/api/v2/dh/nodes", 200), ("/internal/health/metrics", 403),
    )]
    opener = build_opener(ProxyHandler({}), NoRedirect(), StagingHTTPSHandler(address, client.tls_context))
    request = Request(client.base + "/api/v2/dh/nodes", headers={"Origin": "https://obcy.test"})
    try:
        with opener.open(request, timeout=5):
            raise OpsError("Proxy zaakceptowało obcy Origin.")
    except HTTPError as error:
        with error:
            if error.code != 403 or error.headers.get("Access-Control-Allow-Origin"):
                raise OpsError("Polityka Origin nie spełnia kontraktu.")
            responses.append(error.headers)
    if not all(headers.get("X-Content-Type-Options") == "nosniff"
               and headers.get("Referrer-Policy") == "no-referrer"
               and headers.get("Content-Security-Policy") and "no-store" in headers.get("Cache-Control", "")
               for headers in responses):
        raise OpsError("Brak wymaganych nagłówków na odpowiedziach 2xx lub 4xx.")
    print("PASS Origin i nagłówki publicznego proxy na 2xx oraz 4xx.")
