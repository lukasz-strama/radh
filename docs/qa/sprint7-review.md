# Sprint Review 7 — odbiór RADH

| Gate | Kryterium | Wynik |
| --- | --- | --- |
| G01 | 20 równoległych sesji, izolacja użytkowników, wiadomości, logów i K | PASS |
| G02 | Macierz właściciel A/B, 404 i zero cudzych mutacji | PASS |
| G03 | 401, 200 expired bez K, 410 tombstone, 404, mutacje 409 i DELETE 204 | PASS |
| G04 | Izolacja ról, blokada publicznego internal, legacy, publikacji, ACK i K | PASS |
| G05 | Wyścigi i ponowienia, konflikt 409, jedno ID/token przy 100 retry w 60 s | PASS |
| G06 | Nieaktualna odpowiedź, zmiana epoki, anulowanie, wygasanie UI | PASS |
| G07 | TTL i cleanup, limity map 128/256/128/4096 | PASS |
| G08 | 33. działająca i 129. sesja, pełna kolejka C, kontrolowane 503 | PASS |
| G09 | Rate limiting, nieufne XFF, 413 ponad 4 KiB | PASS |
| G10 | Heartbeat, duplikat procesu, restart ról i backend epoch | PASS |
| G11 | Ekspozycja portów, firewall i izolacja stagingu | PASS |
| G12 | TLS 1.2/1.3, hostname, HSTS, odnowienie i alarm <14 dni | PASS |
| G13 | Rotacja wszystkich ról, grace ≤60 s, revoke, ciągłość procesów i brak wycieku | PASS |
| G14 | CSP, CORS, CSRF, brak auth cookies i nagłówki na 2xx/4xx/5xx | PASS |
| G15 | Renderowanie tekstu, stan karty, magazyn tokenów i koniec sesji | PASS |
| G16 | Hardening dziewięciu kontenerów | PASS |
| G17 | CryptoCore i ABI, ASan/UBSan, pełna regresja RSA/DH/MITM | PASS |
| G18 | Metryki i rzeczywisty odbiór alarmów offline, 5xx i ważności TLS | PASS |
| G19 | Bezpieczne logi dziewięciu kontenerów i retencja ≤7 dni | PASS |
| G20 | Digesty, SBOM, aktualna baza CVE i triage | PASS |
| G21 | 20 sesji/15 min, 32/5 min, p95 <2 s, zero naruszeń/OOM/restartów | PASS |
| G22 | 1000 create/delete, cleanup po TTL, RSS poniżej 80% limitu | PASS |
| G23 | Pełny rollback A → B → A, sesja, dane, sekrety i archiwum | PASS |
| G24 | Poufny kanał z właścicielem i potwierdzonym odbiorem | PASS |
| G25 | Ostrzeżenia 32-bitowe, zasady bety, retencja i akceptacja PO | PASS |

## Porównanie ze Sprintem 5

Sprint 5 raportował 3 lokalnie potwierdzone, 16 częściowych i 6 otwartych.
Sprint 7 ma **25/25 PASS w zakresie lokalnego stagingu** po niezależnym
APPROVED Wiktorii w [PR #140](https://github.com/lukasz-strama/radh/pull/140).
To inna metoda oceny: publiczne podkryteria G11/G12/G21/G22 nadal są odroczone.
Akceptację G20, G24 i G25 PO przekazał Technical Lead poza GitHubem. G20
pozostawia 71 HIGH w obrazach (0 CRITICAL); ryzyko zaakceptowano tylko dla
stagingu. G24 ma aktywny prywatny kanał, lecz brak dowodu próbnego zgłoszenia.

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
  157 SKIP. Końcowy CI PR #140: [SUCCESS](https://github.com/lukasz-strama/radh/actions/runs/47174700950).
  [Historyczne CI](evidence/sprint7/ci.txt)
- **DoD**: 9/9 PASS dla końcowego zintegrowanego stanu. Historyczny brak
  review #110/#113/#139 zapisano jako odstępstwo procesowe.
  [Macierz DoD](final-definition-of-done.md)
- **GO — STAGING. NO-GO — PUBLIC.** Wydanie akademickie v1.0.0.
