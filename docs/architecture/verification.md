# Weryfikacja wdrożenia RADH

## Odbiór Sprintu 7

Wyniki dla wydania bazowego `67079d8` obejmują rzeczywisty staging dziewięciu
usług, aktualizację i rollback oraz testy lokalne i CI. Wcześniejsze wyniki
#119 i #139 zachowano poniżej jako historię poszczególnych prób.

- [Release Gates G01–G25](../qa/final-release-gates.md)
- [Definition of Done](../qa/final-definition-of-done.md)
- [Dowody i artefakty Sprintu 7](../qa/evidence/sprint7/README.md)

## PR #139 po integracji rotacji i monitoringu

Baza integracji `163d34f` zawiera PR #136, #137 i #138. Wyniki poniżej
dotyczą zaktualizowanego brancha. Próby VM z wcześniejszego SHA opisano osobno.

| Kontrola | Wynik |
| --- | --- |
| Znormalizowany model stagingu | PASS. Wariant podstawowy 5 usług/2 obrazy, wariant monitoringowy 9 usług/4 obrazy. Walidacja Compose local i LAN także przeszła. |
| Testy wdrożeniowe, bezpieczeństwa i metryk | PASS, 73 testy. |
| Smoke RSA/DH i rotacja tokenów na rzeczywistych procesach przez loopback | PASS, 2 testy. |
| Indeksy Docker Hub Prometheus i Alertmanager dla amd64/arm64 | PASS. Porównano SHA-256 treści indeksów z nagłówkiem rejestru. |
| Składnia skryptu Bash i `git diff --check` | PASS. ShellCheck niedostępny. |
| Build, audyt 9 usług, eksport/import, A → B → A i alarmy na aktualnym SHA | NOT RUN. Socket Dockera na hoście niedostępny. Na VM pozostawiono bieżące wdrożenie do czasu decyzji operatora. |
| SBOM, skany HIGH/CRITICAL oraz triage | NOT RUN na aktualnym SHA. |

[Etapy odbioru VM i pakiet raportów](../../deploy/acceptance/README.md)
przygotowują dowody dla G16, G20 i G23 oraz próby integracyjne G10, G13, G14,
G18 i G19. Niezależny odbiór #127/#128 i publiczny status NO-GO pozostają aktualne.

## Utwardzenie, obrazy i rollback — #120

Weryfikacja z 2026-12-03 na Fedorze 44 x86_64, Python 3.14.10, Compose
5.6.0. Testowano zmiany na gałęzi `chore/120-deployment-hardening`, na bazie
`d4aed8b1cd75995d2d6de392126a5cde271b87cd`.

| Kontrola | Wynik |
| --- | --- |
| Digesty baz Python, Node i Nginx | PASS. Indeksy Docker Hub zbadane po treści i nagłówku rejestru dla `amd64` oraz `arm64`. |
| Model Compose lokalny, LAN i staging | PASS. Sprawdzono składnię i znormalizowany model stagingu pod kątem polityki przed uruchomieniem. |
| Pytest narzędzi deploy, RSA liczbowego i tekstowego, transkryptów oraz węzłów uwierzytelnionych | PASS. 197 testów, z dostępem do tymczasowych socketów loopback. Pierwsza próba w sandboxie zgłosiła 89 błędów setupu socketów. |
| Nowy smoke RSA i uwierzytelnionego DH oraz utrata sesji po restarcie | PASS. Dwa testy na rzeczywistym backendzie i węzłach przez HTTP loopback. Próba w sandboxie zgłosiła błąd setupu socketu. |
| Frontend, w tym reakcja na zmianę epoki | PASS. 49 testów Vitest z `dhApi.unit.test.tsx` i `releaseGate.test.tsx`. |
| Kompilacja CryptoCore i CTest | PASS. 2/2 testy CTest. |
| `git diff --check` oraz składnia skryptów deploy | PASS. |
| Build obrazów, pełny smoke przez Nginx/HTTPS i raport faktycznych kontenerów G16 na VM | PASS dla `rc-a`. Szczegóły próby poniżej. |
| SBOM i skany aktualnych obrazów z triage (G20) | NOT RUN. Brak lokalnego dostępu do Dockera i Trivy. |
| Eksport rzeczywistej pary `rc-a` | PASS po poprawieniu walidacji image ID dla containerd. Na VM zapisano archiwum obu obrazów i SHA-256. |
| Import rzeczywistej pary `rc-a` do lokalnego Dockera na VM | PASS. Sprawdzono SHA-256 archiwum i zgodność identyfikatorów obu obrazów po imporcie w tym samym daemonie. |
| Aktualizacja i rollback A → B → A (G23) | PASS w próbie operatorskiej na VM. Zestaw B miał dwa odrębne obrazy z plikami kontrolnymi. Przywrócono dokładne image ID `rc-a`, pełny smoke przeszedł, a pliki kontrolne B zniknęły z obu obrazów. |
| Utrata sesji (G23) | PASS dla API. Po zmianie epoki stare poświadczenie odrzucono, a smoke utworzył nowe sesje. Krok w przeglądarce wykonał operator po rollbacku. |

Na VM Fedora Server 45 operator zbudował i wdrożył `rc-a` z commita
`2af11bfa2f32657ce0134175a7c931c39a4d2b83`. Pięć usług osiągnęło `healthy`.
Audyt odczytał rzeczywisty `docker inspect` i potwierdził tożsamość obrazów
oraz wymagane zabezpieczenia.
Pierwszy smoke zakończył się timeoutem z samej VM, podczas gdy klient na hoście
otrzymywał 200 z `/healthz`. Po dopuszczeniu odpowiedzi DNAT dla połączeń
zainicjowanych przez VM do własnego proxy ponowne wdrożenie tej pary przeszło
z zaufanym CA. Klient na hoście nadal otrzymuje 200 dla `/healthz`, 403 dla
`/internal` i 308 dla HTTP.

Smoke potwierdził zmianę epoki i odrzucenie starego poświadczenia sesji,
allowlistę proxy, RSA liczbowe, ASCII i UTF-8, klasyczne DH normal i MITM
z dwoma zaobserwowanymi stanami `running`, izolację, idempotencję i cleanup.
Uwierzytelniony DH normal zakończył się dwoma poprawnymi podpisami i ACK.
Uwierzytelniony MITM odrzucił faktyczną podmianę bez ujawnienia K w pierwszej
próbie. Zapisano lokalne potwierdzenie `rc-a.verified.json`.

Pierwszy eksport porównywał lokalne image ID wyłącznie ze skrótami konfiguracji
w tarze. Na Dockerze z magazynem containerd trzeba uwzględnić skrót manifestu
lub indeksu OCI. Walidacja obsługuje oba formaty i sprawdza zgodność danych
Docker i OCI dla platformy wydania. Przeszło 45 testów jednostkowych wdrożenia,
w tym przypadki archiwum z indeksem, manifestem i sprzecznymi danymi.
Powtórzony eksport z poprawką zapisał na VM `rc-a.tar` (74 MiB),
`rc-a.tar.sha256`, manifest i potwierdzenie weryfikacji. Przebieg nie
odtwarzał usług.

Pierwsza próba aktualizacji zatrzymała się na porównaniu odcisków Compose.
Przyczyną był tag interpolowany także w sekcjach szablonów `x-*` zwracanych
przez Compose. Porównanie pomija szablony i nadal sprawdza rozwinięte
ustawienia usług. Zachowano możliwość weryfikacji wcześniejszych manifestów.
Po tej poprawce przeszło 46 testów jednostkowych wdrożenia. Podczas rollbacku
na VM potwierdzono ponowną zmianę epoki i odrzucenie poświadczenia sprzed
restartu backendu.

Manifesty i raporty etapów znajdują się na VM w `.local/releases/`.
Zbiorczy raport operatorski zapisano na VM pod `/tmp/radh120-evidence.json`.
Dostęp do tego pliku z hosta przez QEMU Guest Agent został odrzucony.

[Instrukcja odbioru operatorskiego, polecenia i dowody dla QA](release-operations.md)
zawiera sposób zapisania manifestów, wyników `docker inspect`, raportów
smoke, wyników skanowania i potwierdzenia przywrócenia dokładnych image ID.
Testy danych kontrolnych audytora nie stanowią dowodu rzeczywistego G16.
Ostateczny odbiór G16, G20 i G23 należy do QA i operatora.

## Staging HTTPS — #119

Próby wykonano 2026-12-01. Testy lokalne uruchomiono na Fedora 44
(x86_64) z Compose 5.6.0 i OpenSSL 3.5.9. Staging uruchomiono na VM
Fedora Server 45 i sprawdzono z fizycznej Fedory 44 w prywatnej sieci
libvirt. Obrazy zbudowano z `c80ec8302389ee7ecae6ac7a26b62ae56c54a50f`.
Certyfikat odnowiono poprawionym skryptem `deploy/staging_tls.py` o SHA-256
`61f3d439bc7fd141b67ea2058a8c7e965d2d34ae0190e441f332814dd22a00ef`.
Publiczna beta pozostaje NO-GO.

| Próba | Wynik |
| --- | --- |
| Model JSON Compose lokalnego, LAN i stagingu | PASS. Staging publikuje wyłącznie TCP 80/443 na wskazanym IPv4. Pięć usług ma sondy, a backend i węzły nie publikują portów. |
| Allowlista, nadpisanie XFF i schemat z proxy | PASS porównania konfiguracji po wydzieleniu wspólnego pliku tras. |
| OpenSSL i pytest dla TLS | PASS, 18 testów z regresją allowlisty. Rzeczywisty łańcuch i SAN, ścisły handshake Python, odrzucenie obcej nazwy, zachowanie CA przy odnowieniu i próg 14 dni. |
| Build obrazów, `nginx -t`, start i healthchecki na VM | PASS. `web`, `backend`, Alice, Bob i Mallory osiągnęli `healthy`. |
| Porty z niezależnego klienta (G11) | PASS dla klienta w sieci stagingowej. Skan TCP 1–65535 wykazał wyłącznie otwarte 80 i 443, pozostałe 65 533 porty były filtrowane. `/internal`, `/internal/health/ready`, `/metrics` i `/openapi.json` zwróciły 403. SSH był wyłączony w konfiguracji próby. |
| Zaufany HTTPS i redirect (G12) | PASS. HTTP zwrócił 308 z `Location: https://radh.test/`, HTTPS zwrócił 200 z podanym CA. Serwer przyjął TLS 1.2/1.3, odrzucił TLS 1.0/1.1 alertem `protocol version` i odrzucił nazwę `inna.test` przy weryfikacji klienta. |
| Odnowienie działającego endpointu (G12) | PASS. Numer seryjny zmienił się z `65F536E523C8618CA515AF34949E4C04` na `1811943FEED84888C5431C48626D70A5`. Po przeładowaniu ścisły klient Python potwierdził nowy certyfikat w TLS 1.2/1.3 z tym samym CA. |
| Smoke z fizycznego klienta przez HTTPS | PASS. Allowlista, RSA/keygen, classic normal i MITM, obserwowane dwa stany `running`, autoryzacja, idempotencja, izolacja, diagnostyka i cleanup. |
| HSTS na działającym stagingu (G12) | PASS. Po włączeniu i przeładowaniu Nginx odpowiedzi HTTPS 200 dla `/healthz` i 403 dla `/internal` zawierały `Strict-Transport-Security: max-age=300`. Odpowiedź HTTP 308 zachowała przekierowanie i pomijała HSTS. |
| Trzy laboratoria w przeglądarce | PASS według próby operatora na Firefox. RSA z odszyfrowaniem tekstu, klasyczny DH w Normal i MITM oraz RSA + DH w Normal z dwiema pozytywnymi weryfikacjami. |

Pierwszy smoke zatrzymała ścisła weryfikacja Python z błędem
`Missing Authority Key Identifier`. Po jawnym dodaniu AKI i SKI oraz
odnowieniu certyfikatu smoke przeszedł na działającym stagingu.
Odbiór QA #127/#128 i przyszły odbiór publicznej infrastruktury wymagają
oddzielnych wyników.
Pełny pytest w środowisku autora został przerwany po błędach otwierania
gniazd TCP i zatrzymaniu przy inicjalizacji `TestClient`. Próby
operatorskie na VM są uzupełnieniem testów jednostkowych i komponentowych.
[Polecenia i oczekiwane wyniki](staging.md#weryfikacja-z-niezależnego-klienta)

## Integracja Compose v2 — #87

Data: 2026-11-19. Gałąź chore/87-compose-multi-session, baza
origin/feat/70-multi-session-ui = 5ca0454 (z #82, #85 i #86).
**Publiczna beta pozostaje NO-GO. Runtime Compose nie został tu potwierdzony.**

## Demo LAN — kontrola konfiguracji

Dodano jawną nakładkę compose.lan.yaml dla RADH_LAN_IP. Walidacja Compose
5.6.0 i odczyt modelu JSON: PASS dla 192.168.1.30:8080 i portu 18080; dokładnie
dwa bindy (127.0.0.1 i wskazany LAN), właściwy Origin, brak publikacji backendu,
niezmienione role/mounty/non-root/read-only. Bez zmiennej RADH_LAN_IP wariant
poprawnie odmawia walidacji. Bazowy Compose nadal udostępnia tylko loopback.
Git diff --check: PASS. Rzeczywisty dostęp Safari przez Wi-Fi: NOT RUN w środowisku
autora. Nie deklarujemy sukcesu na telefonie na podstawie config.

Użytkownik potwierdził po poprawce SELinux: wszystkie pięć usług Healthy, smoke
bez diagnostyki zaliczył allowlistę, RSA/keygen, normal i MITM, zaobserwował oba
running, autoryzację/idempotencję/izolację/brak K i cleanup. To wynik hosta
użytkownika dla wariantu localhost, nie dowód dostępności nowego wariantu LAN.
Osobna próba z RADH_DIAGNOSTICS=1 nadal wymaga potwierdzenia.

## Aktualizacja: próba na hoście Fedora i poprawka SELinux

Wyniki przekazane przez użytkownika 2026-11-19: inicjalizator, build obrazów
oraz nginx -t przeszły. Start Compose zatrzymał się na backendzie z błędem
odczytu poświadczenia Alice. Pliki miały poprawne 10001:10001/0400, ale
etykietę user_home_t:s0; alert SELinux wskazywał read procesu python.
Nie jest to zaliczenie pięciu healthy ani smoke.

Na gałęzi fix/87-selinux-secret-mounts dodano jawne chcon tylko trzech plików
w inicjalizatorze, wykonywane na SELinux także dla istniejących tokenów.
Pozostają read-only, create_host_path=false, non-root i 0400. Nie regenerujemy
tokenów ani nie wyłączamy SELinux. Przyczyna potwierdzona kodem Compose 5.6:
Mount API wymuszane przez create_host_path=false nie przenosi opcji SELinux z.

Po poprawce: 5 testów tests/test_deploy/test_secret_labels.py PASS,
składnia Pythona, Compose config i git diff --check PASS. Runtime poprawki
w środowisku autora nadal blokuje docker.sock. Na hoście wykonać:

```sh
sudo docker compose down
sudo python3 deploy/init_secrets.py
sudo ls -lZ .local/secrets
# Każdy plik ma container_file_t:s0, nadal 10001:10001 i 0400.
RADH_DIAGNOSTICS=0 sudo --preserve-env=RADH_DIAGNOSTICS docker compose up -d --force-recreate --wait
python3 deploy/smoke.py
```

Nie jest potrzebna przebudowa obrazu dla samej zmiany hostowego inicjalizatora.
Poniższa tabela zachowuje wcześniejsze wyniki ograniczonego środowiska autora;
nowy wynik użytkownika rozstrzyga powyższa sekcja.

## Rzeczywiste wyniki bieżącej zmiany

| Sprawdzenie | Wynik |
| --- | --- |
| git diff --check, składnia deploy/*.py, sh -n deploy/node-entrypoint.sh | PASS |
| docker compose config --quiet / config --format json | PASS, Compose 5.6.0 |
| Statyczna kontrola pięciu usług, mountów per rola, RO, cap_drop, PID, loopback i dokładnego IP proxy | PASS; nie dowodzi zachowania mountów runtime |
| RADH_HTTP_PORT=18080 RADH_DIAGNOSTICS=1 docker compose config | PASS: port, oba Origin i flagi wszystkich ról spójne |
| docker compose build | NOT RUN runtime — próba exit 1, permission denied na /var/run/docker.sock |
| docker compose run --rm --no-deps web -t | NOT RUN — próba exit 1, brak dostępu do demona |
| docker compose up -d --build --wait i docker compose ps | NOT RUN — obie próby exit 1, ten sam brak dostępu |
| RADH_DIAGNOSTICS=1 docker compose up -d --wait | NOT RUN — próba exit 1, brak dostępu do demona |
| python3 deploy/smoke.py oraz --diagnostics | NOT RUN scenariuszy — obie próby exit 1: środowisko blokuje otwieranie socketów |
| Inicjalizacja sekretów, UID/GID, mount RO, SELinux | NOT RUN runtime; uruchomienie inicjalizatora bez sudo poprawnie odmówiło działania, niczego nie utworzono |
| CMake configure/build, CTest | PASS, 2/2 |
| python3 -m pytest backend/tests/unit -q | PASS, 66 |
| Nowe procesy wielosesyjne i istniejące agenty (tests/test_multi_session + test_nodes + test_mallory_nodes) | PASS, 219 |
| Istniejąca regresja agentów/adaptera i natywnego RSA/DH bez serwera HTTP | PASS, 642 (zestawy się pokrywają, nie sumować) |
| timeout 60s python3 -m pytest -q -o faulthandler_timeout=15 | NOT COMPLETE, exit 124: istniejący TestClient w fixture test_sessions.api; nie ma raportu pełnego zaliczenia |
| npm test | PASS, 37 testów w 2 plikach (w tym 9 nowych przypadków regresji proxy) |
| npm run lint | PASS |
| npm run build | PASS, TypeScript i Vite 8.3.4 |
| Restart backendu i SIGTERM usług | NOT RUN runtime |

Brak vitest/oxlint/tsc na początku rozwiązano instalacją npm ci na hoście użytkownika;
instalacja offline w środowisku nie miała paczki why-is-node-running w cache.
Nie zmieniono locka ani zależności. Testy fetch są jednostkowe, nie dowodzą
uruchomienia Nginx czy wymiany przez prawdziwe kontenery. Nie dodano skip/xfail.

## Polecenia do wykonania na Fedorze z rootful Docker Engine

```sh
test -f .env || cp .env.example .env
sudo python3 deploy/init_secrets.py
sudo docker compose config --quiet
sudo docker compose build
sudo docker compose run --rm --no-deps web -t
sudo docker compose up -d --build --wait
sudo docker compose ps
# Każda sonda kontroluje faktyczne UID/GID/0400/RO i możliwość odczytu:
sudo docker compose exec -T backend python -m deploy.healthcheck backend
sudo docker compose exec -T alice python -m deploy.healthcheck node
sudo docker compose exec -T bob python -m deploy.healthcheck node
sudo docker compose exec -T mallory python -m deploy.healthcheck node
# Wyświetla wyłącznie metadane plików i etykiety, nigdy zawartość:
sudo ls -ldZ .local/secrets
sudo ls -lZ .local/secrets
```

Do kontroli mountów użyj (Compose nie ma przenośnego podpolecenia inspect):

```sh
sudo docker inspect $(sudo docker compose ps -q) --format '{{.Name}} user={{.Config.User}} readonly={{.HostConfig.ReadonlyRootfs}} mounts={{json .Mounts}}'
python3 deploy/smoke.py
RADH_DIAGNOSTICS=1 sudo --preserve-env=RADH_DIAGNOSTICS docker compose up -d --wait
python3 deploy/smoke.py --diagnostics
sudo docker compose up -d --wait
```

Smoke nie wyłącza limitów (create 6/min, burst 2), respektuje Retry-After.
Przed obiema próbami wybierz zgodną konfigurację węzłów: domyślnie .env ma
RADH_DIAGNOSTICS=0, drugi wariant powyżej jawnie ustawia 1. Dla zmienionego portu
użyj --url http://127.0.0.1:PORT. Skrypt nie wypisuje tokenów, kluczy ani K.
Sprawdza dwa osobne ID/tokeny/klucze create, retry create, auth 401/404 bez mutacji,
ukończone normal/MITM, ich wiadomości i historię, zgodność/brak diagnostyki,
DELETE jednego rekordu bez zmiany drugiego, idempotentny DELETE i cleanup finally.
Starty są wysłane równolegle. Skrypt osobno raportuje, czy w snapshotach
rzeczywiście zaobserwowano oba running; ich brak nie jest dowodem współbieżności.

Dodatkowo w dwóch kartach UI utworzyć własne sesje, odświeżyć jedną i usunąć ją
bez wpływu na drugą. Zatrzymać backend podczas aktywnej sesji, uruchomić ponownie
z nowym epoch; potwierdzić utratę starej sesji, rejestrację węzłów i nową wymianę.
Polecenia: sudo docker compose stop backend; sudo docker compose start backend;
sudo docker compose up -d --wait. Potwierdzić brak niekontrolowanych procesów
po sudo docker compose stop i poprawny start. Nie zaliczono tutaj tych scenariuszy.

Próby publicznego API (bez tokenów): /internal i /internal/health/ready →403,
/api/v1/dh/sessions/current oraz heartbeat v1 →404 NOT_FOUND proxy, wiadomości,
ACK i forward pod publicznym v2 →404, POST diagnostyki i niedozwolone metody
znanych tras →403. ID inne niż 32 małe hex →404. GET /api/v2/dh/nodes →200 z epoch.
Docs/OpenAPI/ReDoc →403. Przy wyłączonym legacy sprawdzić też niedostępność v1
bezpośrednio z sieci usług — jest to osobna kontrola wyłączenia routerów backendu.
Nie traktować 404 proxy jako dowodu wyłączenia routerów wewnątrz backendu.

## Definition of Done — stan dowodów

Potwierdzono automatycznie modele konfiguracji, regresję frontendowego epoch,
regresję C/agentów, backendowe jednostki i przygotowanie dokumentacji/CI.
Rozbieżność #68/#69 dotycząca remaining_ttl_seconds w completed jest opisana
w deployment.md; wymaga osobnego uzgodnienia retencji agenta.
Pięć healthy, rzeczywiste mounty/SELinux, RSA i normal/MITM przez proxy, auth
runtime, sygnały i restart pozostają **otwarte**, do wykonania powyższymi poleceniami.
Nie ma podstaw do oznaczenia całego #87 ani publicznego release gate jako zaliczonego.

<details>
<summary>Historyczne wyniki #73 / Compose v1 — nie dotyczą bieżącego uruchomienia v2</summary>

# Weryfikacja lokalna #73

Data: 2026-11-17. Baza: main a37d066, gałąź `chore/73-deployment-threat-model`.
Wyniki odnoszą się do środowiska autora, nie VPS i nie publicznej bety.
Nie zmieniano backendu, węzłów, CryptoCore, frontendu, testów Python ani workflow.
`RACI.md` jest śledzony i dołączony do PR #81; pozostawiono go nietkniętego.
Powinien zostać wydzielony do osobnego commita lub PR, poza zakresem #73.

## Ponowiona weryfikacja po review PR #81

Poniższe wyniki dotyczą poprawek review na bazie ee47d86. Zmieniono wyłącznie
proxy, ręczny smoke i dokumentację. **Publiczna publikacja nadal NO-GO.**

| Sprawdzenie | Rzeczywisty wynik po poprawkach |
| --- | --- |
| `docker compose config --quiet` | **OK**, Compose 5.6.0 |
| `docker compose build` | **ZABLOKOWANE**, exit 1: permission denied na `/var/run/docker.sock`; obrazów nie zbudowano |
| `docker compose run --rm --no-deps web -t` | **ZABLOKOWANE**, exit 1: ten sam brak dostępu do demona; składnia Nginx nie została potwierdzona przez Nginx |
| `docker compose up -d --wait` | **ZABLOKOWANE**, exit 1: ten sam brak dostępu; usług nie uruchomiono |
| `RADH_DIAGNOSTICS=1 docker compose up -d --wait` | **ZABLOKOWANE**, exit 1: ten sam brak dostępu |
| `python3 deploy/smoke.py` oraz `python3 deploy/smoke.py --diagnostics` | **NIEZALICZONE**, oba exit 1 na pierwszej próbie HTTP; dalsze scenariusze RSA/DH/MITM, diagnostyki i resetu nie zostały wykonane |
| `curl --noproxy '*' --max-time 3 -i http://127.0.0.1:8080/api/v1/dh/sessions/current` | **ZABLOKOWANE**, exit 7: failed to open socket: Operation not permitted; brak potwierdzenia HTTP 200/404 |
| Analogiczny curl POST `/api/v1/dh/nodes/alice/heartbeat` | **ZABLOKOWANE**, exit 7: ten sam błąd socketu; brak potwierdzenia blokad proxy runtime |
| `python3 -m py_compile deploy/smoke.py` | **OK**, wyłącznie składnia Pythona |
| `git diff --check` | **OK** |
| SHA-256 `RACI.md` przed i po zmianach | Bez zmian: `75d25baff4e9c921c42ce83e15ae5d9d396841165643bcdcd2a5af54928cc5d4` |

Odczyt konfiguracji potwierdza dokładną lokalizację GET `/current`, współdzielony
limiter/include proxy oraz zachowanie blokad internal i mutacji węzłów. Jest to
przegląd statyczny, nie test działania Nginx. Pozostałe metody `/current`, również
HEAD, są odrzucane przez jawny warunek metody (samo limit_except GET dopuszczałoby
HEAD). TRACE jest odrzucane wcześniej przez Nginx kodem 405. Pełny smoke wymaga hosta z Docker Engine i możliwością otwierania socketów.

### Korekta katalogów tymczasowych Nginx po próbie na hoście użytkownika

Użytkownik uruchomił `sudo docker compose run --rm --no-deps web -t`:
Nginx potwierdził składnię, ale test zakończył się błędem tworzenia
`/var/cache/nginx/fastcgi_temp` na systemie plików tylko do odczytu. Była to
niepełna konfiguracja ścieżek tymczasowych: przekierowano jedynie client body
i proxy. Dodano `fastcgi_temp_path`, `uwsgi_temp_path` i `scgi_temp_path` do
istniejącego zapisywalnego tmpfs `/tmp`, bez wyłączania read_only ani non-root.
Nginx inicjalizuje te katalogi również bez używania odpowiednich upstreamów.

Po poprawce wymagany jest **ponowny build obrazu web**, ponieważ konfiguracja
jest kopiowana podczas budowania (sam restart nie wystarczy):

```sh
sudo docker compose build web
sudo docker compose run --rm --no-deps web -t
sudo docker compose up -d --wait
python3 deploy/smoke.py
```

W środowisku autora ponowna próba `web -t` nadal jest blokowana dostępem do
docker.sock; nie potwierdzono tu działania poprawionego obrazu. Wynik zgłoszony
przez użytkownika dotyczy obrazu sprzed tej korekty.

### Próba po przebudowie web i korekta smoke

Użytkownik potwierdził po przebudowie obrazu: `web -t` zakończył się sukcesem,
a `docker compose up -d --wait` zgłosiło wszystkie pięć usług jako Healthy.
To wyniki z hosta użytkownika, nie z ograniczonego środowiska autora.
Smoke zakończył się błędem przed pierwszym komunikatem sukcesu (w kontrolach proxy).

W skrypcie znaleziono błędne oczekiwanie: dla TRACE wymagano 403 i JSON,
chociaż Nginx odrzuca tę metodę wcześniej kodem 405, z odpowiedzią spoza
ErrorResponse aplikacji. Poprawiono oczekiwanie na dokładne 405; nadal sprawdzana
jest odmowa dostępu. Pozostałe testowane metody /current wymagają 403.
Dodano komunikaty rozbieżności metody/ścieżki/statusu oraz błędów HTTP bez
wypisywania odpowiedzi, sekretów i querystringów. To usuwa zidentyfikowany błąd
smoke; pełna przyczyna konkretnego uruchomienia wymaga potwierdzenia ponowną próbą.

Po korekcie zaliczono kontrolę składni Pythona i `git diff --check`.
Ponownie uruchomić `python3 deploy/smoke.py` na hoście użytkownika; sama zmiana
skryptu hostowego nie wymaga przebudowy obrazów. Sukces RSA/DH/MITM i diagnostyki
nadal nie został potwierdzony.

## Wcześniejsze wyniki bazowego #73 — nie uruchomiono ponownie po review

Poniższe wyniki zachowano jako historię weryfikacji wcześniejszej wersji. Nie są
dowodem poprawnego działania zmienionej konfiguracji proxy ani nowego smoke.

| Sprawdzenie | Rzeczywisty wynik |
| --- | --- |
| `docker compose config --quiet` | OK, Docker Compose 5.6.0; ponowione po edycjach |
| Normalizacja Compose i kontrola pól | OK: 5 usług non-root, read_only, capabilities ALL usunięte, no-new-privileges, limity CPU/RAM/PID, sondy; tylko port web na 127.0.0.1; internal services |
| `RADH_HTTP_PORT=18080 RADH_DIAGNOSTICS=1 docker compose config` | OK; port i flagi trzech węzłów mają oczekiwane wartości |
| `sh -n deploy/node-entrypoint.sh` | OK |
| `python3 -m py_compile deploy/healthcheck.py deploy/smoke.py` | OK; to kontrola składni, nie uruchomienie sond kontenerowych |
| `docker compose --progress plain build` | **ZABLOKOWANE**: permission denied na `/var/run/docker.sock`; obrazy nie zostały zbudowane |
| `docker compose up -d --wait` | **ZABLOKOWANE**: ten sam brak dostępu do demona; usług nie uruchomiono |
| `python3 deploy/smoke.py` | **NIEZALICZONE w tym środowisku**: brak działającego Compose i blokada socketów; nie potwierdza działania proxy ani wymiany sieciowej |
| Nginx `-t`, sondy UID/read-only, routing proxy i prywatna sieć runtime (wersja bazowa) | **NIEWYKONANE**: brak demona i hostowego nginx; config Compose nie jest walidacją nginx.conf |
| CMake configure/build i `ctest --test-dir crypto-core/build --output-on-failure` | **2/2 zaliczone**, dotychczasowa regresja modexp/RSA/DH + natywny keygen |
| Wybrany istniejący zestaw pytest bez fixture HTTP | **642 zaliczone**, Python 3.14.8 / pytest 9.0.2; zawiera procesowe testy Alice/Bob i Mallory z rzeczywistym C |
| `timeout 25s python3 -m pytest -q -o faulthandler_timeout=10` | **PRZERWANE limitem**, exit 124; zatrzymanie w inicjalizacji istniejącego TestClient, brak pełnego raportu zaliczenia |
| Dodatkowy smoke przez HTTPX ASGI i rzeczywistą bibliotekę C | OK: keygen 61/53/17 → 3233/17/2753/3120; RSA 65 →2790 i odwrotność →65; DH demo 8/19/2/2. Nie obejmuje Nginx/TCP/Compose |
| `npm --prefix frontend run lint` | OK |
| `npm --prefix frontend run build` | OK, Vite 8.3.4; istniejący kod UI bez zmian |
| `git diff --check` | OK |

Komenda zaliczonego zestawu regresyjnego:

```sh
python3 -m pytest \
  tests/test_dh_nodes/test_backend_unit.py \
  tests/test_dh_nodes/test_nodes.py \
  tests/tests_mitm/test_mallory_nodes.py \
  tests/tests_rsa/test_core_valid.py \
  tests/tests_rsa/test_core_invalid.py \
  tests/tests_rsa/test_core_vs_reference.py \
  tests/tests_dh/test_dh_core_valid.py \
  tests/tests_dh/test_dh_core_invalid.py \
  tests/tests_dh/test_dh_vs_reference.py -q
```

Dodatkowy smoke ASGI uruchomiono jednorazowym skryptem poza repozytorium,
z okresowym wybudzaniem pętli asyncio. Powód: środowisko blokuje zarówno
`socket(AF_INET)`, jak i `socketpair.send()` błędem `PermissionError(1)`.
Nie podmieniano obliczeń C, tras ani odpowiedzi API. Nie oznacza to zaliczenia
pełnego pytest lub testów kontenerów. Nie dodano skip/xfail ani osłabionych asercji.

## Do wykonania na lokalnym hoście z dostępem do Docker Engine

```sh
docker compose config --quiet
docker compose build
docker compose run --rm --no-deps web -t
docker compose up -d --wait
docker compose ps
python3 deploy/smoke.py
# Osobna próba jawnej diagnostyki na wolnym środowisku:
RADH_DIAGNOSTICS=1 docker compose up -d --wait
python3 deploy/smoke.py --diagnostics
# Backend jest dostępny wyłącznie w prywatnej sieci, nie jako port hosta.
curl -i http://127.0.0.1:8080/api/v1/dh/sessions/current
# GET: 200 z bieżącą sesją, albo 404 SESSION_NOT_FOUND przed pierwszą sesją.
# 403 dla GET oznacza regresję proxy.
curl -i -X POST http://127.0.0.1:8080/api/v1/dh/sessions/current
# POST /current: 403 FORBIDDEN (także HEAD/PUT/PATCH/DELETE/OPTIONS).
# TRACE /current: 405 z Nginx, bez wymogu JSON ErrorResponse.
curl -i http://127.0.0.1:8080/internal/health/ready
# /internal: 403 FORBIDDEN, bez przekazania do backendu.
curl -i -X POST http://127.0.0.1:8080/api/v1/dh/nodes/alice/heartbeat
# Heartbeat: 404 NOT_FOUND z proxy, nie 204 z backendu.
docker compose logs --tail=100 web backend alice bob mallory
docker compose down
```

Ręczny smoke najpierw sprawdza blokady metod /current, internal, heartbeat,
messages POST, ACK, forward i POST diagnostyki. Potem sprawdza RSA i czeka na węzły. Tworzy własną sesję
created, pobiera ją przez GET /current, odzyskuje ID z odpowiedzi i anuluje ją,
sprawdzając stan cancelled. Na końcu wykonuje normal/MITM. Nie wymaga deterministycznych
sekretów ani zmian backendu. Przy błędzie skrypt kończy się kodem niezerowym;
nie uruchamiać go na zajętej globalnej sesji v1.

Dodatkowa próba UI po utracie lokalnego stanu: na wolnym Compose utworzyć sesję,
odświeżyć stronę i użyć resetu/anulowania. W narzędziach sieciowych potwierdzić
GET /current →200, następnie POST /{odzyskane_id}/cancel →200 ze statusem
cancelled. Powtórzyć dla running, zanim wymiana się zakończy (w razie potrzeby
zatrzymać na chwilę Boba, a po próbie ponownie go uruchomić). Nie anulować cudzej
lokalnej demonstracji. Ten scenariusz nie został wykonany w środowisku autora.
/current znika dopiero w v2, wdrażanym atomowo w #68–70.

Dodatkowo sprawdzić 413 dla body >4 KiB, CSP/no-store na sukcesach i błędach, odtwarzanie
po zmianie IP backendu oraz user/capabilities/read-only/limity przez Docker inspect.
Uruchomienie poleceń G01–G25 wymaga przyszłego kodu #68–71, nie obecnego v1.
Publiczna publikacja i testy obciążeniowe nie były wykonywane.

</details>
