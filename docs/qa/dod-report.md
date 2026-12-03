# Odbiór Definition of Done — RADH v1.0.0 (#127)

PBI nadrzędne: #132. Sprint 7 (30.11–04.12.2026), feature freeze.
Autor odbioru: Wiktoria (QA). Zatwierdzenie: **Łukasz**.
Metodyka i raport --> Michał (dokumentacja papierowa).

## Środowisko i wersja

| Pole | Wartość |
| --- | --- |
| SHA (finalny) | `67079d8` (main po #139, 3.12.2026) |
| Data przebiegu | 2026-12-03 |
| System / przeglądarki | Windows 11 (lokalnie) + Ubuntu (CI), Chrome 131, Firefox 133 |
| Python / Node / CMake | 3.13.9 / 26.13.1 / 4.1.0 |
| Artefakty | `wyniki-testow` (JUnit), `wyniki-e2e-ui-chrome`, `wyniki-e2e-ui-firefox` (JUnit + zrzuty) |

## Metodyka

1. **Nie duplikujemy testów.** Każde kryterium wskazuje istniejące testy z #71, #107/#118
   i testy zespołu; nowe testy dopisujemy tylko tam, gdzie dowodu brak.
2. **Niezależna referencja.** Wyniki z C, API i UI porównujemy z obliczeniem w Pythonie
   (`pow`, `hashlib.sha256`, Miller–Rabin, logarytm dyskretny dla małego p), nie z samą aplikacją.
3. **Wyniki osobno.** `tests/qa_summary.py` liczy PASS / FAIL / ERROR / SKIP / XFAIL / XPASS
   z JUnit XML; SKIP i XFAIL nigdy nie są PASS. To samo podsumowanie jest w CI.
4. **UI automatycznie i ręcznie.** Selenium (Chrome, Firefox × 360/390/768/1440 px) plus
   ręczny przegląd trzech zakładek i niezależna ocena czytelności przez drugą osobę.
5. **Jeden SHA.** Wszystkie dowody z jednego commitu `main`; zmiana kodu = nowy przebieg.

Komendy (z katalogu głównego, venv aktywny):

```
cmake -S crypto-core -B crypto-core/build && cmake --build crypto-core/build
ctest --test-dir crypto-core/build --output-on-failure
python -m pytest tests --junitxml=pytest-results.xml
python -m pytest backend/tests/unit --junitxml=backend-unit-results.xml
cd frontend && npm ci && npm run lint && npm test && npm run build && cd ..
RADH_E2E=1 python -m pytest tests/test_ui_e2e --junitxml=e2e-results.xml
python tests/qa_summary.py --list skip,xfail pytest-results.xml backend-unit-results.xml e2e-results.xml
```

## Macierz dowodów — 9 kryteriów DoD

| # | Kryterium | Dowód (testy / artefakt) | Status |
| --- | --- | --- | --- |
| 1 | **Obliczenia w C** — RSA, DH, podpisy liczone przez CryptoCore | CTest; `tests/tests_rsa/test_core_vs_reference.py`, `test_signatures_core.py`, `test_decrypt_core.py`; `tests/tests_dh/test_dh_vs_reference.py`; `tests/test_crypto_qa/test_transcript_signatures.py` (ctypes, 1000 zmian → 0 przyjętych) | PASS automatycznie (`67079d8`) |
| 2 | **Sekrety lokalne** — klucze prywatne i K tylko w procesach, nie w API/UI/logach | `test_crypto_qa/test_signed_dh_processes.py::test_no_private_material_in_responses_or_logs`; `test_multi_session_live/test_ms_regression.py::test_without_diagnostics_opt_in_keys_are_never_exposed`; UI `test_ui_rsa_cycle.py::test_private_key_not_persisted`, `test_ui_dh.py::test_dh_without_diagnostics_hides_keys`; `frontend/tests/releaseGate.test.tsx` (G15) | PASS automatycznie (`67079d8`) |
| 3 | **Niezależne procesy** — Alice, Bob, Mallory jako osobne procesy | `test_multi_session_live/test_ms_parallel.py::test_twenty_concurrent_sessions_ten_normal_ten_mitm` (różne PID), `test_ms_lifecycle.py::test_node_restart_fails_old_sessions_and_new_instance_serves_new_ones`; `test_crypto_qa/test_signed_dh_processes.py` | PASS automatycznie (`67079d8`) |
| 4 | **Zgodny kontrakt API** — statusy, kody błędów, format jak w `multi-session.md` | `test_ms_authorization.py` (401/404/410), `test_ms_limits.py` (413/429/503), `tests_rsa/test_api_robustness.py::test_framework_errors_use_common_error_format`; `test_crypto_qa/test_rsa_numeric_text.py`, `test_signed_dh_attacks.py` | PASS automatycznie (`67079d8`) |
| 5 | **Kontrolowane błędy** — złe dane i awarie dają 4xx/503 z komunikatem, nie 500 i nie crash | `tests_rsa/test_api_robustness.py` (seria złych żądań, brak biblioteki → 503), `test_ms_lifecycle.py` (timeout, restart, awaria Mallory); UI `test_ui_errors.py` (walidacja, odrzucenie, węzeł offline, restart backendu) | PASS automatycznie (`67079d8`) |
| 6 | **Rzeczywiste zdarzenia** — log zdarzeń odzwierciedla prawdziwy przebieg | `test_ms_parallel.py::test_messages_ids_are_scoped_per_session`, `test_ms_races.py`; UI `test_ui_dh.py::test_dh_comparison_and_event_log` (7 zdarzeń normal, 9 MITM) | PASS automatycznie (`67079d8`) |
| 7 | **Czytelny UI** — trzy zakładki, Chrome/Firefox, 360/390/768/1440 px | E2E: `test_ui_layout.py`, `test_ui_rsa*.py`, `test_ui_dh.py`, `test_ui_rsadh.py`, `test_ui_input.py`, `test_ui_defects.py` (BUG-UI-01/02/03 jako regresja, bez xfail); **checklista ręczna poniżej** + niezależny odbiór czytelności | automatycznie PASS; **czeka test ręczny + niezależny odbiór** |
| 8 | **Powtarzalna weryfikacja** — każdy odtworzy wynik z README i CI | Komendy wyżej + README („Przygotowanie i kompilacja”, „Cały system przez Docker Compose v2”) przejrzane na czystym klonie; zielone CI z podsumowaniem PASS/FAIL/SKIP/XFAIL | **czeka przejście README + link CI** |
| 9 | **Integracja po review** — każdy PR sprintu ma review innego członka i zielone CI | Lista PR-ów Sprintu 7 z reviewerem i statusem CI (tabela niżej) | **czeka uzupełnienie reviewerów** |

## Wyniki zbiorcze (finalny SHA)

Wkleić wynik `python tests/qa_summary.py …`:

| Raport | PASS | FAIL | ERROR | SKIP | XFAIL | XPASS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CTest | 2 | 0 | 0 | 0 | 0 | 0 |
| pytest (tests) | 1661 | 0 | 0 | 168 | 0 | 0 |
| pytest (backend unit) | 95 | 0 | 0 | 0 | 0 | 0 |
| Vitest | 135 | 0 | 0 | 0 | 0 | 0 |
| E2E Chrome + Firefox | 168 | 0 | 0 | 0 | 0 | 0 |

Przebieg 2026-12-03 na `67079d8` (Linux): pytest 1661 PASS / 0 FAIL / 168 SKIP (E2E bez flagi),
backend unit 95, CTest 2/2. #139 zmienił tylko wdrożenie i testy wdrożeniowe (bez frontendu, backendu,
węzłów i C), więc wynik E2E i Vitest z `163d34f` dotyczy tego samego kodu; finalny dowód E2E = CI na PR.
Windows 11: testy tylko-linuksowe kończą się FAIL/ERROR (BUG-TEST-01), wynik odbioru opiera się na Linux/CI.

SKIP w `pytest tests` bez `RADH_E2E=1` to testy E2E uruchamiane osobno — wymienić je, nie liczyć jako PASS.

## Znane defekty

| Defekt | Stan | Dowód |
| --- | --- | --- |
| BUG-UI-01 | naprawiony (#90) | `test_ui_defects.py::test_bug_ui_01_…` PASS |
| BUG-UI-02 | naprawiony (#133) — **bez xfail** | `test_ui_defects.py::test_bug_ui_02_…` PASS, Vitest bez `it.fails` |
| BUG-UI-03 | naprawiony (#90) | `test_ui_defects.py::test_bug_ui_03_…` PASS |
| BUG-NODE-01 | naprawiony | `tests/test_dh_nodes/test_secret_range.py` PASS |
| BUG-API-01 (zły komunikat przy d = 0) | naprawiony (#136) | `tests_rsa/test_api_rsa.py` — komunikat „Wykładnik prywatny musi być większy od 0.” PASS |

## Test ręczny UI — checklista

Każda kratka: Chrome i Firefox, szerokości 360 / 390 / 768 / 1440 px (DevTools → tryb urządzenia).

| Scenariusz | Chrome | Firefox | Uwagi |
| --- | --- | --- | --- |
| **RSA:** generuj klucze krok po kroku, szyfruj/deszyfruj liczbę, tekst „Zażółć gęślą jaźń 🔐”, błędne dane | | | |
| **DH:** normal i MITM, z diagnostyką i bez, Reset, przeładowanie strony | | | |
| **RSA + DH:** podpisana wymiana normal (podpisy poprawne), MITM (podpis odrzucony, K ukryty), Reset | | | |
| Obsługa klawiaturą (Tab, Enter, strzałki w zakładkach) | | | |
| Brak poziomego przewijania strony, wzory i tabele czytelne na 360 px | | | |
| Komunikaty błędów po polsku, zrozumiałe bez wiedzy technicznej | | | |
| Ostrzeżenie „edukacyjne, nie do prawdziwych danych” widoczne | | | |

**Niezależny odbiór czytelności:** `[imię]`, `[data]`, uwagi: `[…]`.

## Integracja i review — PR-y Sprintu 7

| PR | Tytuł | Reviewer | CI | Zmergowany |
| --- | --- | --- | --- | --- |
| #133 | fix(ui): usuń BUG-UI-02 i popraw łamanie wzorów | `[…]` | `[…]` | tak |
| #134 | feat(deploy): lokalne środowisko stagingowe z HTTPS (#119) | `[…]` | `[…]` | tak |
| #135 | feat(ui): edukacyjny charakter i hierarchia informacji (#126) | `[…]` | `[…]` | tak |
| #136 | fix(api): usuń pozostałe defekty i zweryfikuj kontrakty (#122) | `[…]` | `[…]` | tak |
| #137 | feat(security): rotacja tokenów ról (#123) | `[…]` | `[…]` | tak |
| #138 | feat(ops): monitoring i bezpieczne logi (#124) | `[…]` | `[…]` | tak |
| #139 | chore(deploy): hardening kontenerów i rollback (#120) | `[…]` | `[…]` | tak |
| #… | `[…]` | | | |

## Decyzja
**[PASS / FAIL] 9/9 kryteriów DoD** na SHA `[…]`.
Autor: Wiktoria, `[2026-12-03]`. Zatwierdził: `[imię]`, `[2026-12-03]`.