# Sprint Review 7 — odbiór RADH

| Gate | Kryterium | Wynik |
| --- | --- | --- |
| G01 | 20 równoległych sesji, izolacja użytkowników, wiadomości, logów i K | PENDING INDEPENDENT REVIEW |
| G02 | Macierz właściciel A/B, 404 i zero cudzych mutacji | PENDING INDEPENDENT REVIEW |
| G03 | 401, 200 expired bez K, 410 tombstone, 404, mutacje 409 i DELETE 204 | PENDING INDEPENDENT REVIEW |
| G04 | Izolacja ról, blokada publicznego internal, legacy, publikacji, ACK i K | PENDING INDEPENDENT REVIEW |
| G05 | Wyścigi i ponowienia, konflikt 409, jedno ID/token przy 100 retry w 60 s | PENDING INDEPENDENT REVIEW |
| G06 | Nieaktualna odpowiedź, zmiana epoki, anulowanie, wygasanie UI | PENDING INDEPENDENT REVIEW |
| G07 | TTL i cleanup, limity map 128/256/128/4096 | PENDING INDEPENDENT REVIEW |
| G08 | 33. działająca i 129. sesja, pełna kolejka C, kontrolowane 503 | PENDING INDEPENDENT REVIEW |
| G09 | Rate limiting, nieufne XFF, 413 ponad 4 KiB | PENDING INDEPENDENT REVIEW |
| G10 | Heartbeat, duplikat procesu, restart ról i backend epoch | PENDING INDEPENDENT REVIEW |
| G11 | Ekspozycja portów, firewall i izolacja stagingu | PENDING INDEPENDENT REVIEW |
| G12 | TLS 1.2/1.3, hostname, HSTS, odnowienie i alarm <14 dni | PENDING INDEPENDENT REVIEW |
| G13 | Rotacja wszystkich ról, grace ≤60 s, revoke, ciągłość procesów i brak wycieku | PENDING INDEPENDENT REVIEW |
| G14 | CSP, CORS, CSRF, brak auth cookies i nagłówki na 2xx/4xx/5xx | PENDING INDEPENDENT REVIEW |
| G15 | Renderowanie tekstu, stan karty, magazyn tokenów i koniec sesji | PENDING INDEPENDENT REVIEW |
| G16 | Hardening dziewięciu kontenerów | PENDING INDEPENDENT REVIEW |
| G17 | CryptoCore i ABI, ASan/UBSan, pełna regresja RSA/DH/MITM | PENDING INDEPENDENT REVIEW |
| G18 | Metryki i rzeczywisty odbiór alarmów offline, 5xx i ważności TLS | PENDING INDEPENDENT REVIEW |
| G19 | Bezpieczne logi dziewięciu kontenerów i retencja ≤7 dni | PENDING INDEPENDENT REVIEW |
| G20 | Digesty, SBOM, aktualna baza CVE i triage | PENDING INDEPENDENT REVIEW |
| G21 | 20 sesji/15 min, 32/5 min, p95 <2 s, zero naruszeń/OOM/restartów | PENDING INDEPENDENT REVIEW |
| G22 | 1000 create/delete, cleanup po TTL, RSS poniżej 80% limitu | PENDING INDEPENDENT REVIEW |
| G23 | Pełny rollback A → B → A, sesja, dane, sekrety i archiwum | PENDING INDEPENDENT REVIEW |
| G24 | Poufny kanał z właścicielem i potwierdzonym odbiorem | PENDING INDEPENDENT REVIEW |
| G25 | Ostrzeżenia 32-bitowe, zasady bety, retencja i akceptacja PO | PENDING INDEPENDENT REVIEW |

## Porównanie ze Sprintem 5

Sprint 5 raportował 3 lokalnie potwierdzone, 16 częściowych i 6 otwartych.
Sprint 7 przypisuje status na podstawie wykonanego testu i osobno ujmuje
niezależny odbiór. Dodatni pomiar bez zatwierdzenia to PENDING INDEPENDENT
REVIEW. Obie klasyfikacje mierzą inny etap odbioru. Sprint 7: 25/25 ocenionych, 25 oczekujących na niezależny odbiór, 0 FAIL. G20 ma 71 HIGH z oceną redukcji ryzyka dla obecnej konfiguracji i 0 CRITICAL po wdrożeniu czterech obrazów. G24 ma potwierdzony włączony kanał, lecz brak potwierdzonego odbioru próbnego zgłoszenia.

## Obciążenie i izolacja

| Próba VM | Peak running | p95 poprawnych żądań | Maks. RAM VM | Maks. RSS backendu |
| --- | ---: | ---: | ---: | ---: |
| 20 sesji, 15 min | 20 | 53,042 ms | 1096,352 MiB | 56,629 MiB |
| 32 sesje, 5 min | 32 | 57,307 ms | 1086,598 MiB | 57,074 MiB |

Pięć IP, 328 ukończonych wymian, 328 cudzych odczytów zwróciło 404.
Zero błędów izolacji, OOM, nieplanowanych restartów i 5xx w próbach
obciążeniowych. Trzeci create z jednego IP został odrzucony z 429 i
Retry-After. W izolacji 100 retry przez Nginx trwało 6,906 s i dało jedno ID
oraz jeden token. 1000 cykli create/delete loopback trwało 4,3 s,
RSS wzrósł o 432 KiB. Po obciążeniu liczniki sesji wróciły do zera.
Próba TTL na VM wygasiła rekordy bez K. Końcowy RSS po tej próbie to 56 352 KiB.
[Wykres](evidence/sprint7/load.png) · [Dane](evidence/sprint7/load-summary.json)

## Rotacja, alarmy i rollback

- Alice, Bob i Mallory przeszli rotację, wygaśnięcie dawnego tokenu,
  natychmiastowe odwołanie i izolację. Zachowana epoka i PID.
- Odbiornik zapisał Alice firing po 54,7 s, resolved po 28,7 s od
  przywrócenia roli, 5xx firing po 25,7 s i TLS firing po 20,4 s.
  [Czasy UTC](evidence/sprint7/alerts.txt)
- Dziewięć usług przeszło A → B → A i pełny smoke na każdym etapie.
  Przywrócono identyfikatory A, potwierdzono historię Prometheusa
  i eksport/import czterech obrazów. Firefox pokazał komunikat o
  utracie sesji i pozwolił utworzyć nową.
  [Protokół obrazów](evidence/sprint7/cve-and-images.txt) · [Firefox](evidence/sprint7/ui.txt)

## Sanitizery, SBOM, CI i decyzja

- CTest 2/2 z ASan, UBSan i LeakSanitizer. [Wynik](evidence/sprint7/sanitizers.txt)
- Zestaw A miał 312 HIGH i 12 CRITICAL. Cztery wdrożone obrazy mają 71 HIGH
  i 0 CRITICAL w ponownym skanie z nowymi SBOM. Audyt lockfile Python po
  poprawce ma 0 ustaleń. [Triage](evidence/sprint7/cve-triage.md) i
  [wdrożenie](evidence/sprint7/g20-deployed.txt).
- Bazowe CI `67079d8` zielone. 1661 pytest PASS, 157 SKIP, 95 testów backendu,
  135 Vitest, Chrome 84 i Firefox 84. Lokalne zmiany odbiorowe 1663 pytest PASS,
  157 SKIP. Aktualny CI gałęzi odbiorowej: [PR #140](https://github.com/lukasz-strama/radh/pull/140/checks).
  [Historyczne CI](evidence/sprint7/ci.txt)
- **DoD**: 9/9 ocenionych, 8 z dodatnim dowodem technicznym, 1 FAIL.
  Końcowy odbiór niezależny oczekuje. [Macierz DoD](final-definition-of-done.md)
- **NO-GO — STAGING dla formalnego odbioru. NO-GO — PUBLIC.**
