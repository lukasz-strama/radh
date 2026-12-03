# Końcowy odbiór Release Gates RADH

Odbiór techniczny [#128](https://github.com/lukasz-strama/radh/issues/128)
dla [#132](https://github.com/lukasz-strama/radh/issues/132). Autor pomiarów:
Codex, na zlecenie operatora, 2026-12-03. Kandydat bazowy `main`
`67079d81a4824aa3fa0739d6b2f1de8ada24848d`, w tabeli `67079d8`.
Staging to dedykowana VM Fedora Server, KVM, 2 vCPU/4 GiB, dziewięć usług
i lokalny HTTPS. Fedora oznacza host z izolowaną regresją loopback.
Dowody z CI i środowisk są powiązane w [indeksie](evidence/sprint7/README.md).

Po [APPROVED Wiktorii w PR #140](https://github.com/lukasz-strama/radh/pull/140)
i zielonym [CI](https://github.com/lukasz-strama/radh/actions/runs/47174700950)
wyniki stagingowe przyjęto do końcowego odbioru. Akceptację G20, G24 i G25
Product Ownera przekazał Technical Lead jako decyzję spoza GitHuba; nie jest to
komentarz ani podpis PO w repozytorium. Dla G24 brak dowodu próbnego zgłoszenia
pozostaje jawnym odstępstwem zaakceptowanym w zakresie stagingu. Wiersze
`NOT RUN` w historycznych artefaktach zachowują pierwotny zakres pomiaru.
Kryteria i wartości progowe pochodzą z [release gate](../security/release-gate.md).

| Gate | Kryterium | Wynik | Dowód | SHA | Środowisko | Data | Reviewer |
| --- | --- | --- | --- | --- | --- | --- | --- |
| G01 | 20 równoległych sesji, izolacja użytkowników, wiadomości, logów i K | PASS | Loopback z trzema rzeczywistymi procesami, 10 normal i 10 MITM w 4,733 s. VM osiągnęła 20 i 32 jednocześnie running; 328 ukończonych wymian i 328 cudzych odczytów zwróciło 404. Test obciążeniowy bez opt-in K, izolację diagnostyki sprawdziła regresja live. [Pomiary](evidence/sprint7/load-summary.json) | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| G02 | Macierz właściciel A/B, 404 i zero cudzych mutacji | PASS | Przeszły macierz metod, testy tokenów i niezmienności zasobu z `test_ms_authorization.py` oraz smoke HTTPS. [Dowody #122](issue-122-api-contract-evidence.md) | 67079d8 | Fedora, VM, CI | 2026-12-03 | Wiktoria, PR #140 |
| G03 | 401, 200 expired bez K, 410 tombstone, 404, mutacje 409 i DELETE 204 | PASS | Testy cyklu życia, właścicielskich mutacji i widoczności poświadczeń, w tym odczyt usuniętej sesji po nowej epoce w Firefox. [#122](issue-122-api-contract-evidence.md) | 67079d8 | Fedora, VM, CI | 2026-12-03 | Wiktoria, PR #140 |
| G04 | Izolacja ról, blokada publicznego internal, legacy, publikacji, ACK i K | PASS | Macierz poświadczeń ról i właścicieli, smoke allowlisty proxy oraz skan portów. [Skan](evidence/sprint7/ports.txt) | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| G05 | Wyścigi i ponowienia, konflikt 409, jedno ID/token przy 100 retry w 60 s | PASS | 100 retry przez rzeczywisty izolowany Nginx w 6,906 s (6000/min, burst 128), jedno ID i token, jedno zdarzenie, konflikt 409. Osobny test loopback i stagingowy 429 z domyślnymi limitami. [Protokół](evidence/sprint7/proxy-candidate.txt) | 67079d8 | Fedora, CI, izolowany Docker na VM | 2026-12-03 | Wiktoria, PR #140 |
| G06 | Nieaktualna odpowiedź, zmiana epoki, anulowanie, wygasanie UI | PASS | Testy AbortController, opóźnionych odpowiedzi, expired 200 i 404/410, rzeczywiste ponowne utworzenie sesji po restarcie. [Firefox](evidence/sprint7/ui.txt) | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| G07 | TTL i cleanup, limity map 128/256/128/4096 | PASS | Testy krótkiego TTL i limitów kolekcji oraz [1000 create/delete](evidence/sprint7/1000-cycles.txt). | 67079d8 | Fedora, CI | 2026-12-03 | Wiktoria, PR #140 |
| G08 | 33. działająca i 129. sesja, pełna kolejka C, kontrolowane 503 | PASS | Testy sprawiedliwości i pełnej kolejki C. Dodatkowa próba domyślnych progów 128/32 potwierdziła 129. create i 33. start →503 w izolowanym backendzie. [Test](evidence/sprint7/default-capacity.txt) | 67079d8 | Fedora, CI | 2026-12-03 | Wiktoria, PR #140 |
| G09 | Rate limiting, nieufne XFF, 413 ponad 4 KiB | PASS | Limity backendu z testów, aktywny Nginx nadpisuje XFF adresem peer. Pięć niezależnych IP bez fałszowania XFF. Trzeci create z jednego IP i dziewiąta żywa sesja zwróciły 429 z Retry-After. Body >4 KiB: 413. [TTL i limity](evidence/sprint7/ttl.txt), [aktywny proxy](evidence/sprint7/secrets.txt) | 67079d8 | Fedora, VM, CI | 2026-12-03 | Wiktoria, PR #140 |
| G10 | Heartbeat, duplikat procesu, restart ról i backend epoch | PASS | Rzeczywiste restarty w suite live, testy duplikatu instancji, zmiana epoki i odrzucenie starych sesji po podmianie obrazów na VM. | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| G11 | Ekspozycja portów, firewall i izolacja stagingu | PASS | Zewnętrzny względem VM klient przeskanował 65 535 portów TCP. Otwarte 80/443, 65 533 filtrowane. Internal i metryki za proxy zablokowane. Publiczny ingress i SSH administracyjny są odroczone. [Skan](evidence/sprint7/ports.txt) | 67079d8 | Host → VM | 2026-12-03 | Wiktoria, PR #140 |
| G12 | TLS 1.2/1.3, hostname, HSTS, odnowienie i alarm <14 dni | PASS | TLS 1.2/1.3, odmowa 1.0/1.1 i obcej nazwy, 308 i HSTS. Zachowane [odnowienie #119](../architecture/verification.md#staging-https--119) z tym samym CA. Odbiornik zapisał próbę alarmu TLS w 20,4 s, po próbie przywrócono snapshot certyfikatu stagingu. Publiczny TLS/ACME odroczony. | 67079d8 | Host → VM | 2026-12-03 | Wiktoria, PR #140 |
| G13 | Rotacja wszystkich ról, grace ≤60 s, revoke, ciągłość procesów i brak wycieku | PASS | Trzy role przeszły grace 25 s, odwołanie, odrzucenie starych i izolację nowych poświadczeń. PID/epoch pozostały stałe, aktualizacja tokena zachowuje instance_id w kliencie zgodnie z kontraktem i testem live. Skan 1048 obiektów Git, 40 warstw, dist, env dziewięciu usług i logów nie wykazał sprawdzanych tokenów. [Skan](evidence/sprint7/secrets.txt) | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| G14 | CSP, CORS, CSRF, brak auth cookies i nagłówki na 2xx/4xx/5xx | PASS | Nieufny Origin odrzucony. CSP, no-store, no-referrer na 2xx/4xx, a po kontrolowanym zatrzymaniu backendu także na HTTP 504. [Firefox](evidence/sprint7/policy.txt) potwierdził brak cookies. | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| G15 | Renderowanie tekstu, stan karty, magazyn tokenów i koniec sesji | PASS | `releaseGate.test.tsx` i testy klienta sprawdzają bezpieczne renderowanie, expired/DELETE/404/410, storage i brak przejścia po starym epoch. E2E używa produkcyjnego buildu, 84 PASS w każdej przeglądarce. | 67079d8 | Fedora, CI | 2026-12-03 | Wiktoria, PR #140 |
| G16 | Hardening dziewięciu kontenerów | PASS | Rzeczywiste inspect, non-root, capabilities, no-new-privileges, read-only, tmpfs, sieci, mounty, sekrety, CA oraz limity. Raport `03-final-67079d8-a-runtime.json` na VM. | 67079d8 | VM | 2026-12-03 | Wiktoria, PR #140 |
| G17 | CryptoCore i ABI, ASan/UBSan, pełna regresja RSA/DH/MITM | PASS | CTest 2/2 z trzema sanitizerami. Pytest 1661 PASS i 157 SKIP, backend 95 PASS, Vitest 135, lint i build PASS. [ASan/UBSan i CI](evidence/sprint7/README.md) | 67079d8 | Fedora, CI | 2026-12-03 | Wiktoria, PR #140 |
| G18 | Metryki i rzeczywisty odbiór alarmów offline, 5xx i ważności TLS | PASS | Cztery cele UP, prywatne metryki. Lokalny odbiornik: Alice firing 54,7 s i resolved 28,7 s, HTTP 5xx firing 25,7 s, TLS firing 20,4 s. Pierwszą próbę przerwał warunek DNS, poprawka przypięła adres przy ścisłym TLS. Odbiornik zapisał zdarzenia; QA zaakceptowała zbiorczy raport. Odbioru alarmu przez konkretną osobę nie przypisano bez osobnego potwierdzenia. [Czasy UTC](evidence/sprint7/alerts.txt) | 67079d8 | VM | 2026-12-03 | Wiktoria, PR #140 |
| G19 | Bezpieczne logi dziewięciu kontenerów i retencja ≤7 dni | PASS | Canary HTTPS i 5xx na VM potwierdziły brak sprawdzanych markerów i poświadczeń w logach wszystkich usług. Audyt proxy obejmuje konfigurację zapisów i logi kontenera. Brak wdrożonego APM. Potwierdzono efektywną retencję i prawa journald. [Wynik](evidence/sprint7/alerts.txt) | 67079d8 | VM | 2026-12-03 | Wiktoria, PR #140 |
| G20 | Digesty, SBOM, aktualna baza CVE i triage | PASS | Zestaw `g20-candidate-20261203` wdrożony na VM: 9 healthy, audyt runtime, pełny smoke i monitoring PASS. Cztery faktycznie uruchomione obrazy ponownie zeskanowane: 71 HIGH, 0 CRITICAL; wszystkie 71 wpisów przypisano do 22 CVE i oceniono ścieżki osiągalności w bieżącej konfiguracji. Pozostałe HIGH są obecne w obrazach; ocena redukcji ryzyka została zaakceptowana przez PO dla lokalnego stagingu według informacji TL. [Triage](evidence/sprint7/cve-triage.md), [wynik wdrożenia](evidence/sprint7/g20-deployed.txt) | 7837ff4 | VM, host | 2026-12-03 | Wiktoria, PR #140; PO — decyzja przekazana przez TL |
| G21 | 20 sesji/15 min, 32/5 min, p95 <2 s, zero naruszeń/OOM/restartów | PASS | 20 sesji przez 900 s i 32 przez 300 s po rozgrzewce, 5 IP bez zmiany XFF, peak running 20/32. p95 53,042 / 57,307 ms. 0 naruszeń izolacji, OOM, zmian PID/restartów i 5xx. Trzeci create z jednego IP dostał 429. Pomiar docelowego VPS odroczony. [Wykres](evidence/sprint7/load.png) | 67079d8 | VM | 2026-12-03 | Wiktoria, PR #140 |
| G22 | 1000 create/delete, cleanup po TTL, RSS poniżej 80% limitu | PASS | 1000 cykli po rozgrzewce w 4,3 s, wzrost RSS 432 KiB. Maksimum VM 1096,352 MiB, backend 57,074 MiB przy limicie 512 MiB. Po obciążeniu wszystkie liczniki sesji wróciły do 0. Osobna próba domyślnego TTL na stagingu potwierdziła wygasłe rekordy bez K oraz zero created/running. RSS po próbie 56 352 KiB. [CSV](evidence/sprint7/load-memory.csv) | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| G23 | Pełny rollback A → B → A, sesja, dane, sekrety i archiwum | PASS | Pełny audyt i smoke trzech etapów, nowe epoch, dokładne image ID A po rollbacku, zachowane sekrety/TLS/firewall/Prometheus. Eksport/import czterech obrazów ze sprawdzeniem SHA-256. Firefox potwierdził utratę i odzyskanie pracy. [Zestawy](evidence/sprint7/cve-and-images.txt), [UI](evidence/sprint7/ui.txt) | 67079d8, B: 191607f | VM, Firefox | 2026-12-03 | Wiktoria, PR #140 |
| G24 | Poufny kanał z właścicielem i potwierdzonym odbiorem | PASS | API repozytorium potwierdziło `enabled: true` dla Private Vulnerability Reporting; [SECURITY.md](../../SECURITY.md) zawiera bezpośredni adres formularza. Brakuje dowodu próbnego zgłoszenia i wskazania zastępcy; PO zaakceptował G24 w zakresie stagingu według informacji TL. To jawne odstępstwo, nie potwierdzenie wykonania próby. [Dowód](evidence/sprint7/private-reporting.txt), [#130](https://github.com/lukasz-strama/radh/issues/130) | 087285d | GitHub | 2026-12-03 | Wiktoria, PR #140; PO — decyzja przekazana przez TL |
| G25 | Ostrzeżenia 32-bitowe, zasady bety, retencja i akceptacja PO | PASS | [Ostrzeżenie w Firefox na stagingu](evidence/sprint7/ui-warning.png), zasady prywatności widoczne w UI, 7 dni w konfiguracji i w testach; PO zaakceptował G25 według informacji TL. [Plan produktu](../product/public-beta-plan.md) | 67079d8 | VM, CI | 2026-12-03 | Wiktoria, PR #140; PO — decyzja przekazana przez TL |

Wyłącznie publiczne części G11 (ekspozycja i firewall), G12 (domena, certyfikat
publiczny i ACME) oraz G21/G22 (pomiary na docelowym VPS) mają oddzielny status
**DEFERRED — PUBLIC**. Statusy w macierzy opisują odpowiedniki techniczne
w zakresie stagingu. Żadna próba nie wystawiała RADH publicznie.

Bazowe workflowy oraz [CI PR #140](https://github.com/lukasz-strama/radh/actions/runs/47174700950) są zielone.
Stan DoD opisuje [osobny raport](final-definition-of-done.md).
**Decyzja końcowa: GO — STAGING, NO-GO — PUBLIC.**
Pozostałe 71 HIGH nie zostało usuniętych; PO zaakceptował udokumentowaną
redukcję ryzyka wyłącznie dla lokalnego stagingu. Publiczna ekspozycja,
certyfikat publiczny i pomiary VPS pozostają odroczone.

## Stan odbioru

| Miara | Wynik |
| --- | ---: |
| Ocenione bramki | 25/25 |
| PASS | 25 |
| FAIL | 0 |
| NOT RUN | 0 |
| DEFERRED — PUBLIC jako całe bramki | 0 |
| Odroczone publiczne podkryteria stagingowych G11/G12/G21/G22 | 4 |
| PENDING INDEPENDENT REVIEW | 0 |
| DoD po końcowym odbiorze integracji | 9/9 |

Na VM zweryfikowano ponownie pełny smoke HTTPS oraz dziewięć usług healthy na
zestawie `g20-candidate-20261203`. Wcześniejszy stan zestawu A, timer
monitoringu, przywrócenie TLS i usunięcie adresów testowych udokumentowano
w poprzednim protokole.
[Końcowy stan VM](evidence/sprint7/vm-final.txt) · [Końcowy smoke i TTL](evidence/sprint7/ttl.txt) · [Brak aktywnych awarii i sieci testowych](evidence/sprint7/active-final.txt)

Zielone CI w archiwalnym raporcie dotyczy bazowego SHA. Pełny lokalny pytest
zmian odbiorowych przeszedł z 1663 PASS i 157 SKIP. Obrazy kandydujące
zbudowano, wdrożono i ponownie przeskanowano. Bieżący wynik CI gałęzi
odbiorowej należy odczytać z [PR #140](https://github.com/lukasz-strama/radh/pull/140/checks).
[Historyczne zestawienie CI](evidence/sprint7/ci.txt)
