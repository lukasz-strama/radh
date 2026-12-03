# #123 — pakiet dowodowy G10, G13 i G14

Data przygotowania: 2026-12-03. Dokument mapuje automatyczne i operatorskie
dowody; nie deklaruje publicznego GO. Reviewer wpisuje SHA i wyniki CI/stagingu.

| Obszar | Dowód automatyczny | Dowód operatorski |
| --- | --- | --- |
| Niezależne tokeny/pliki | `test_secret_labels.py`, `test_role_token_rotation.py` | UID/GID/0400, oddzielne mounty, skan Git/build/image/env/log |
| Rotacja wszystkich ról | `test_ms_token_rotation.py::test_all_role_tokens_rotate_with_bounded_grace_and_no_global_outage` | Alice/Bob/Mallory kolejno na stagingu, PID przed/po |
| Grace i odwołanie | `test_role_token_rotation_grace_and_expiry`, `test_rotate_all_roles_and_revoke_old_token` | stary token działa tylko w grace, po deadline/revoke zwraca 401 |
| Atomowy reload | `test_role_token_reload_is_atomic_and_rejects_grace_over_60_seconds`, `test_interrupted_rotation_duplicate_for_same_role_is_safe` | uszkodzony plik nie podmienia aktywnego snapshotu; naprawa przez `reload` |
| Fencing/restart G10 | `test_epoch_instance_and_duplicate_instance_fencing`, `test_node_restart_fails_old_sessions_and_new_instance_serves_new_ones`, `test_backend_restart_changes_epoch_and_drops_sessions` | kontrolowany restart roli i backendu, brak cross-session writes |
| CORS/CSRF G14 | `test_foreign_origin_rejected_even_with_valid_token` | obcy Origin odrzucony; brak auth cookies i wildcard CORS |
| Nagłówki G14 | `test_security_headers.py` | odczyt 2xx/4xx/5xx przez stagingowy HTTPS: CSP, no-referrer, nosniff, no-store |

## Krótkie zestawy

```sh
python -m pytest \
  backend/tests/unit/test_coordinator_http.py \
  tests/test_multi_session/test_internal_http.py \
  tests/test_deploy/test_secret_labels.py \
  tests/test_deploy/test_role_token_rotation.py \
  tests/test_deploy/test_security_headers.py
```

Integracja procesowa, przeznaczona dla CI/QA:

```sh
python -m pytest \
  tests/test_multi_session_live/test_ms_token_rotation.py \
  tests/test_multi_session_live/test_ms_authorization.py \
  tests/test_multi_session_live/test_ms_lifecycle.py
```

## Formularz odbioru stagingowego

| Pole | Wynik |
| --- | --- |
| SHA / obrazy po digest | |
| Konfiguracja `ROLE_TOKEN_GRACE_SECONDS` | 60 lub mniej |
| Alice: nowy / stary w grace / stary po deadline | |
| Bob: nowy / stary w grace / stary po deadline | |
| Mallory: nowy / stary w grace / stary po deadline | |
| PID/instance backend, Alice, Bob, Mallory przed i po | |
| Normal/MITM/authenticated po każdej rotacji | |
| Fencing i kontrolowane restarty | |
| CORS/CSRF oraz nagłówki 2xx/4xx/5xx | |
| Skan Git/build/image/env/log bez sekretów | |
| Artefakty JUnit i logi zredagowane | |

Brak dowolnego wiersza lub dowodu z `release-gate.md` pozostawia G13/G14
otwarte. Materiał nie zastępuje odbioru operatora ani review innego członka.
