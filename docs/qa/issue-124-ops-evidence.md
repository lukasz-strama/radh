# #124 — pakiet dowodowy G18–G19

Data przygotowania: 2026-12-03. To formularz odbioru, nie deklaracja wykonania
testów ani publicznego GO. Dowody muszą pochodzić z tej samej wersji obrazów/SHA.

| Obszar | Dowód automatyczny/konfiguracyjny | Dowód operatorski ze stagingu |
| --- | --- | --- |
| Prywatność monitoringu | brak `ports`, sieć `internal`, proxy deny `/internal` | skan portów klienta i próba `/internal/health/metrics` →403 |
| Backend i sesje | `test_metrics.py`; stałe surface/status/state/role | cele Prometheusa UP, wykres aktywnych sesji i odrzuceń |
| Kontenery i zasoby | `test_ops_monitoring.py`; kolektor bez docker.sock | CPU/RAM, stan/health wszystkich usług, miejsce logów |
| Alarm roli | `RadhRoleUnavailable`, `for: 30s` | `stop alice`, alarm faktycznie odebrany i resolved |
| Alarm 5xx | jednorazowy loopback canary, test reguł promtool | `audit_logs.py`, odebrany `RadhHttp5xx` |
| TLS <14 dni | 1 209 600 s i `alerts.test.yml` | alert z tymczasowego certyfikatu + powrót do właściwego snapshotu |
| Bezpieczne logi | safe Nginx format, allowlista odbiornika | brak markerów/tokenów w web/backend/nodes/proxy error/monitoring |
| Retencja | Prometheus 7d/1GB, Alertmanager 168h, journald 7d/512MB | efektywna konfiguracja journald, prawa 0750/0640 |

## Wyniki

| Pole | Wynik / odnośnik |
| --- | --- |
| SHA i digesty obrazów | |
| Data, VM, operator odbierający | |
| Dziewięć usług i cele Prometheusa | |
| Brak portów monitoringu z klienta | |
| Alarm Alice offline: firing/resolved | |
| Alarm kontrolowanego 5xx | |
| Alarm TLS <14 dni | |
| Canary Authorization/Idempotency-Key/p/q/e/DH/K | |
| Audyt proxy error log i brak APM | |
| Retencja i prawa plików | |
| Wyniki CI/promtool | |

Nie dołączać pełnych env dumpów, tokenów, request body ani niezredagowanych
logów. Brak dowolnego dowodu pozostawia G18/G19 otwarte.
