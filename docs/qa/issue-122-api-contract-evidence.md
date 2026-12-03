# #122 — dowody kontraktów API dla QA

Data przygotowania: 2026-12-03. Zakres: S7-04, G02–G05 oraz G07–G09.
Dokument jest indeksem powtarzalnych testów i konfiguracji. Raport JUnit z CI
oraz SHA commita należy dołączyć do odbioru; sam opis nie oznacza publicznego GO.

## BUG-API-01 i kontrakt RSA

- `tests/tests_rsa/test_api_rsa.py::test_zero_private_exponent_reports_private_exponent`
  sprawdza oba endpointy deszyfrowania. Dla `private_exponent=0` wymagane są
  HTTP 422, `INVALID_EXPONENT` i komunikat
  `Wykładnik prywatny musi być większy od 0.`
- `tests/tests_rsa/test_api_rsa.py::test_openapi_documents_private_exponent_and_decrypt_statuses`
  sprawdza wymagane pole w obu schematach oraz udokumentowane statusy HTTP.
- `docs/architecture/multi-session.md`, sekcja 6, jest przeglądowym kontraktem
  pól, odpowiedzi i `error.code`; `backend/README.md` zawiera macierz błędów
  deszyfrowania.

## Macierz gate → automatyczny dowód

| Gate | Dowód automatyczny | Potwierdzany warunek |
| --- | --- | --- |
| G02 | `test_ms_authorization.py::test_foreign_owner_token_is_404_and_changes_nothing` | Macierz read/start/cancel/delete/events/diagnostics dla obcego tokenu; 404 i brak mutacji |
| G03 | `test_missing_or_malformed_bearer_is_401`, `test_tombstone_is_410_only_for_owner`, `test_ms_lifecycle.py::test_created_session_expires_then_tombstone_then_404`, `test_token_only_in_create_response` | 401/404/410, cykl active→expired→tombstone→404, brak tokenów w widoku i logu |
| G04 | `test_internal_requires_role_token`, `test_role_token_cannot_act_as_other_role`, `test_owner_cannot_perform_node_operations`, `test_node_token_cannot_create_or_control_sessions` | Rozdział credential types, ról i public/internal |
| G05 | `test_ms_races.py`, `test_hundred_parallel_retries_return_one_session`, `test_default_create_rate_limits_retries_too` | Idempotencja równoległych operacji i konflikt treści; jedno ID/token; retry podlega limiterowi |
| G07 | `test_create_retry_cache_expires`, `test_tombstones_are_bounded`, `test_thousand_create_delete_cycles_keep_memory_bounded`, jednostkowe testy zegara i pojemności w `backend/tests/unit/test_coordinator.py` | TTL/cleanup i ograniczone kolekcje; 1000 create/delete bez liniowego wzrostu RSS |
| G08 | `test_global_session_capacity`, `test_running_capacity_and_fair_continuation`, `backend/tests/unit/test_coordinator_http.py::test_crypto_capacity_is_released_after_error` | Limity 128/32 i pełna kolejka C, bez naruszenia działających sesji |
| G09 | `test_default_create_rate_limits_retries_too`, `test_body_size_and_media_type_limits`, `test_public_read_rate_limit_per_token`, `test_create_rate_applies_to_retry_and_bucket_storage_is_bounded` | Domyślne 6/min/IP burst 2, `Retry-After`, 4 KiB, limit tokenu i ograniczona mapa bucketów |

## Dwie obowiązkowo oddzielne konfiguracje G05/G09

Próba 100 retry używa wyłącznie lokalnej konfiguracji procesu testowego:

```text
CREATE_RATE_PER_MINUTE=6000
CREATE_RATE_BURST=128
```

Test wysyła 100 równoległych żądań z tym samym
`Idempotency-Key` i `X-Backend-Epoch` w czasie krótszym niż 60 s. Wszystkie
zaakceptowane odpowiedzi muszą zawierać to samo ID i token, a historia tylko
jedno `session_created`.

Osobny test G09 uruchamia backend bez nadpisania limiterów. Obowiązują
wartości produkcyjne `CREATE_RATE_PER_MINUTE=6` i `CREATE_RATE_BURST=2`:
dwa żądania są przyjęte, trzecie (także retry z cache) zwraca
`429 RATE_LIMITED` z `Retry-After`. Ta próba nie może korzystać z konfiguracji
100 retry.

## Uruchomienie i artefakty

Lokalny szybki przebieg 2026-12-03:

```sh
PYTHONPATH=backend:. .test-venv/bin/python -m pytest \
  backend/tests/unit tests/tests_rsa/test_api_rsa.py -q
```

Wynik: **145 passed** w 1,24 s; jedno ostrzeżenie deprecacji `TestClient`.
Na prośbę użytkownika nie uruchamiano długich testów live. Poniższe
polecenie pozostaje zakresem CI/QA i nie jest deklarowane jako lokalnie wykonane.

```sh
cmake -S crypto-core -B crypto-core/build
cmake --build crypto-core/build
.test-venv/bin/python -m pytest \
  tests/tests_rsa/test_api_rsa.py \
  backend/tests/unit \
  tests/test_multi_session_live/test_ms_authorization.py \
  tests/test_multi_session_live/test_ms_lifecycle.py \
  tests/test_multi_session_live/test_ms_races.py \
  tests/test_multi_session_live/test_ms_limits.py \
  --junitxml=issue-122-results.xml
```

Do QA przekazać: SHA commita, `issue-122-results.xml`, log CI, efektywną
konfigurację obu prób limiterów i ten dokument. Testy publicznego proxy,
stagingu i release gate pozostają osobnym dowodem operatorskim; nie wolno na
podstawie lokalnego wyniku deklarować publicznego GO.
