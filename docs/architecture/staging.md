# Lokalny staging RADH z HTTPS

Staging #119 działa na jednej dedykowanej VM Linux z 2 vCPU, 4 GiB RAM i
około 25 GiB miejsca na repozytorium i obrazy. Klient łączy się z
`https://radh.test` w kontrolowanej sieci. Nginx publikuje porty 80 i 443
na prywatnym IPv4 VM, serwuje frontend i przekazuje do FastAPI wyłącznie
trasy z tej samej allowlisty co lokalny Compose i LAN. Port 80 tylko
przekierowuje. Wewnętrzny port 8443 pozwala Nginx działać jako UID/GID 101,
z systemem plików tylko do odczytu i z dotychczasowymi ograniczeniami Compose.

Backend, Alice, Bob i Mallory rozmawiają przez sieć `services`.
Uvicorn ufa tylko statycznemu adresowi Nginx w tej sieci. Proxy nadpisuje
`X-Forwarded-For` adresem peer i przekazuje `X-Forwarded-Proto` z własnego
schematu. Backend dopuszcza Origin `https://radh.test`. Sonda web korzysta
z osobnego portu 8081 na loopback kontenera. Zaufane HTTPS sprawdza się
niezależnie od stanu healthchecków.

## VM, pakiety i nazwa hosta

1. Przydziel VM jeden interfejs do wydzielonej sieci prywatnej z ustalonym
   adresem IPv4 i podłącz kontrolowanego klienta. Przykład używa interfejsu
   `enp1s0`, VM `192.168.56.20/24` i klienta `192.168.56.10`. Przy dostępie
   wychodzącym potrzebnym do budowania użyj NAT bez przekierowań przychodzących
   z Internetu. Przykładowy firewall zakłada statyczny adres interfejsu.
2. Na Fedora Linux zainstaluj narzędzia. Docker Engine musi działać jako
   rootful z Compose 2.24.4 lub nowszym, który obsługuje `!override`.
   Jeśli pakiet Compose nie jest dostępny w dystrybucji, użyj instrukcji
   Docker Engine dla Fedory i pakietu `docker-compose-plugin`.
   [Instalacja Docker Engine na Fedorze](https://docs.docker.com/engine/install/fedora/)
3. Na kliencie dodaj wpis w `/etc/hosts` lub odpowiedniku systemowym.
   Przykład `192.168.56.20 radh.test`. Zweryfikuj adres przez
   `getent ahostsv4 radh.test`. Dla usług Compose wybierz podsieć inną
   niż sieć VM i pozostałe sieci Dockera.

```sh
sudo dnf install git openssl python3 curl nftables moby-engine docker-compose
docker compose version
ip -4 -brief address
```

Wszystkie dalsze polecenia `staging` wykonuj w katalogu sklonowanego RADH
na VM. Przed pierwszym startem wykonaj poniższą konfigurację firewalla.

## Firewall VM

Na konsoli dedykowanej VM skopiuj
`deploy/staging-firewall.nft.example` do `/etc/radh-staging.nft`.
Zmień `staging_nic`, `staging_ip` i `client_net` na ustalone wartości.
Jeśli używasz SSH, dodaj pokazaną regułę TCP 22 i wpisz adres lub CIDR
autoryzowanego klienta administracyjnego. W pozostałych przypadkach pozostaw
regułę 22 zakomentowaną i wyłącz usługę SSH na VM.

Docker może przekierować porty przed filtrem INPUT, m.in. omijając zwykłe
reguły ruchu przychodzącego na hoście. Własny łańcuch nftables filtruje
na `prerouting` z priorytetem `-150`, między śledzeniem połączeń a DNAT
Dockera. Reguły badają adres i port hosta, pozwalają na nowe połączenia
wyłącznie z jawnych sieci i odrzucają pozostały ruch z interfejsu
stagingowego, w tym ruch IPv6. Blokada obejmuje również próby bezpośredniego
routingu do podsieci kontenerów od strony tego interfejsu. Reguły Dockera
i istniejące firewalld pozostają włączone. Jeśli dodatkowa polityka blokuje
zamierzone połączenie, sprawdź reguły i liczniki obu zapór.
[Docker i firewall](https://docs.docker.com/engine/network/packet-filtering-firewalls/) ·
[Kolejność haków Netfilter](https://wiki.nftables.org/wiki-nftables/index.php/Netfilter_hooks)

Smoke uruchamiany na samej VM łączy się z jej adresem stagingowym. Odpowiedź
od kontenera przechodzi przez most Dockera i przed odwróceniem NAT nadal ma
adres VM jako cel. Reguła przed blokadą innych interfejsów dopuszcza wyłącznie
kierunek odpowiedzi w ustanowionym połączeniu po DNAT, którego pierwotny adres
źródłowy i docelowy to adres VM, a port docelowy to TCP 80 lub 443. Przy
aktualizacji istniejącego pliku zachowaj lokalne wartości interfejsu, adresów
i ewentualną regułę SSH. Porównaj pliki i dodaj regułę przed pierwszym `drop`.

```sh
sudo install -m 0600 deploy/staging-firewall.nft.example /etc/radh-staging.nft
sudoedit /etc/radh-staging.nft
sudo nft -c -f /etc/radh-staging.nft
sudo nft -f /etc/radh-staging.nft
sudo nft list table inet radh_staging
```

Żeby reguła obowiązywała również po restarcie i przed automatycznym startem
kontenerów, skonfiguruj na VM `/etc/systemd/system/radh-staging-firewall.service`.
Sprawdź ścieżkę `nft` przez `command -v nft` i dostosuj ją w pliku.

```ini
[Unit]
Description=Firewall lokalnego stagingu RADH przed DNAT
Before=docker.service

[Service]
Type=oneshot
ExecStart=/usr/bin/nft -f /etc/radh-staging.nft
RemainAfterExit=yes
```

Dodaj na VM przez `sudo systemctl edit docker.service` zależność:

```ini
[Unit]
Requires=radh-staging-firewall.service
After=radh-staging-firewall.service
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now docker
sudo systemctl is-active radh-staging-firewall.service
```

Jeśli Docker był już uruchomiony przed konfiguracją jednostek, zaplanuj
jego restart na dedykowanej VM i ponownie sprawdź aktywność usługi przed
publikacją portów. Zmiany reguł wczytuj z konsoli VM przez
`sudo nft -c -f /etc/radh-staging.nft` i `sudo nft -f /etc/radh-staging.nft`.
Przy odbiorze zapisz liczniki po próbach z zewnętrznego klienta. Docker API
pozostaw na lokalnym gnieździe Unix. Na VM nie konfiguruj listenerów TCP
2375/2376 ani montowania gniazda do usług RADH.

## CA, zaufanie i start usług

Zestawy przeznaczone do odbioru stagingowego uruchamiaj zgodnie z
[procedurą budowania, aktualizacji i rollbacku](release-operations.md).
Poniższy start bez manifestu służy do pierwszej kontroli konfiguracji VM.

```sh
cp -n .env.staging.example .env.staging
${EDITOR:-vi} .env.staging
sudo python3 deploy/init_secrets.py
sudo python3 deploy/staging_tls.py init
sudo python3 deploy/staging_tls.py check
staging() { sudo docker compose --env-file .env.staging -f compose.yaml -f compose.staging.yaml "$@"; }
staging config --quiet
staging config
staging build
staging run --rm --no-deps web -t
staging up -d --wait
staging ps
```

Dla odbioru #124 używaj pełnej funkcji `ops` z trzecią nakładką i wykonaj
instalację hostowego timera zgodnie z
[runbookiem monitoringu](../operations/monitoring.md):

```sh
ops() { sudo docker compose --env-file .env.staging \
  -f compose.yaml -f compose.staging.yaml -f compose.monitoring.yaml "$@"; }
ops config --quiet
ops up -d --wait
ops ps
```

`staging config` bez nakładki monitoringu ma wykazać dokładnie pięć usług, a
`ops config` dziewięć usług. Oba warianty mają dokładnie dwa mapowania web
(`IP:80 → 8080/tcp` i `IP:443 → 8443/tcp`), brak mapowania 8080 na hoście
oraz brak publikacji portów backendu i węzłów.

`init` tworzy CA oraz certyfikat serwera z SAN `DNS:radh.test`.
CA jest ważne 3650 dni, a certyfikat serwera 90 dni. Klucz CA jest na VM
w `.local/tls/ca.key`, z trybem 0600 w katalogu 0700. Przechowuj kopię pary
CA w chronionym miejscu. Zastąpienie CA wymaga jawnej decyzji operatora
i ponownego zaufania klientów. Przy niekompletnej parze przywróć brakujący
plik z kopii. Nginx dostaje wyłącznie `.local/tls/server/` jako bind mount
tylko do odczytu. Klucz serwera i certyfikat są w jednym pliku PEM
czytelnym przez grupę 101. Polecenia TLS etykietują dla SELinux tylko
katalog Nginx i jego pliki. Katalog `.local/tls/` jest wyłączony z Git
i kontekstu budowania.

Wyeksportuj na VM wyłącznie publiczny certyfikat i sprawdź odcisk:

```sh
sudo install -m 0644 .local/tls/ca.crt /tmp/radh-staging-ca.crt
openssl x509 -in /tmp/radh-staging-ca.crt -noout -fingerprint -sha256
```

Przenieś `radh-staging-ca.crt` do kontrolowanego klienta zaufanym kanałem
i zweryfikuj odcisk. Do prób CLI wystarczy podanie pliku CA. Do demo
w przeglądarce zaimportuj CA jako zaufane CA dla stron WWW w profilu
testowym lub w magazynie systemowym klienta. Na kliencie Fedora, jeśli
przeglądarka korzysta z magazynu systemowego, wykonaj przykładowo:

```sh
sudo install -m 0644 radh-staging-ca.crt /etc/pki/ca-trust/source/anchors/radh-staging-ca.crt
sudo update-ca-trust
```

W przeglądarce z odrębnym magazynem wybierz import w sekcji certyfikatów
CA. Po demo usuń wpis z profilu lub magazynu testowego i odśwież go.

## Weryfikacja z niezależnego klienta

Wykonuj te próby wyłącznie na własnej VM. Raport powinien zawierać datę,
SHA (`git rev-parse HEAD` na VM), wersje Compose i OpenSSL, status pięciu
usług, opis klienta i wyniki poleceń. Przy lokalnych zmianach bez commita
zapisz również `git diff --stat HEAD`. Na kliencie przygotuj `curl`,
`openssl` i `nmap`.

```sh
STAGING_IP=192.168.56.20
CA="$PWD/radh-staging-ca.crt"
curl --noproxy '*' --resolve "radh.test:80:$STAGING_IP" -sS -D - -o /dev/null http://radh.test/
curl --noproxy '*' --resolve "radh.test:443:$STAGING_IP" --cacert "$CA" -fsS -D - -o /dev/null https://radh.test/
for path in /internal /internal/health/ready /metrics /openapi.json; do
  curl --noproxy '*' --resolve "radh.test:443:$STAGING_IP" --cacert "$CA" -sS -i "https://radh.test$path"
done
curl --noproxy '*' --resolve "radh.test:443:$STAGING_IP" --cacert "$CA" -sS -i \
  -H 'Origin: https://obcy.test' https://radh.test/api/v2/dh/nodes
nmap -Pn -sT -p- --reason "$STAGING_IP"
```

Oczekiwane są `308` z `Location: https://radh.test/`, następnie `200`
i nagłówki CSP, Referrer-Policy i X-Content-Type-Options. Przed aktywacją
HSTS nagłówka Strict-Transport-Security nie ma. Ścieżki internal, metryk,
OpenAPI i niedozwolony Origin dają `403` z `Cache-Control: no-store`.
Oczekiwane porty TCP z sieci demo to 80 i 443. TCP 22 sprawdź zarówno
z sieci administracyjnej, jeśli jej używasz, jak i z klienta demo
nieautoryzowanego do SSH. Z klienta spoza `client_net` sprawdź brak
dostępu do 80/443. Na VM dodatkowo sprawdź `sudo ss -lntp`, konfigurację
Dockera i liczniki `sudo nft list table inet radh_staging`. Wyniki
klienta i VM stanowią lokalny materiał dowodowy G11.

```sh
for version in -tls1_2 -tls1_3; do
  openssl s_client -connect "$STAGING_IP:443" -servername radh.test \
    -verify_hostname radh.test -verify_return_error -CAfile "$CA" "$version" -brief </dev/null
done
for version in -tls1 -tls1_1; do
  openssl s_client -connect "$STAGING_IP:443" -servername radh.test \
    -verify_hostname radh.test -verify_return_error -CAfile "$CA" \
    -cipher 'DEFAULT:@SECLEVEL=0' "$version" -brief </dev/null
done
openssl s_client -connect "$STAGING_IP:443" -servername radh.test \
  -verify_hostname inna.test -verify_return_error -CAfile "$CA" -brief </dev/null
```

Dwa pierwsze handshaki mają przejść z poprawnym łańcuchem zaufania.
Dla TLS 1.0/1.1 oczekiwane jest odrzucenie przez serwer z alertem
`protocol version`. Zmniejszony poziom szyfrów działa tylko w kliencie
testu starego TLS i pozwala wysłać ClientHello. Lokalny błąd klienta
bez próby negocjacji wymaga powtórzenia z klienta obsługującego daną wersję.
Test `inna.test` ma zostać odrzucony z powodu niezgodności hostname.

Na VM lub innym kontrolowanym kliencie z checkoutem RADH uruchom
smoke RSA oraz klasycznego i uwierzytelnionego DH. Domyślna konfiguracja węzłów ma
`RADH_DIAGNOSTICS=0`. Opcję `--diagnostics` użyj po jawnym opt-in węzłów.
Smoke przypina prywatny IPv4, używa `radh.test` w SNI i weryfikuje zaufanie
tylko do podanego CA.

```sh
python3 deploy/smoke.py --url https://radh.test --staging-ip "$STAGING_IP" --ca-file "$CA"
```

W przeglądarce klienta wykonaj próbę trzech laboratoriów. W RSA wygeneruj
klucz, zaszyfruj i odszyfruj wiadomość. W klasycznym DH sprawdź przebieg
normal i MITM. W zakładce RSA + DH sprawdź zakończenie podpisanej sesji
normal z dwoma pozytywnymi weryfikacjami. Zapisz wyniki bez sekretów sesji.

Po potwierdzeniu zaufania klienta do CA oraz poprawnej konfiguracji TLS
włącz HSTS na VM i ponów odczyt nagłówków z HTTPS oraz HTTP.

```sh
sudo python3 deploy/staging_tls.py enable-hsts
staging exec web nginx -t
staging exec web nginx -s reload
```

Oczekuj `Strict-Transport-Security: max-age=300` na HTTPS także dla
odrzuconych tras API. Odpowiedź HTTP nadal tylko przekierowuje i pomija HSTS.
Wyłączenie to `disable-hsts`, sprawdzenie konfiguracji i przeładowanie.
Wpis już zapisany przez przeglądarkę wygaśnie po maksymalnie 300 s.

## Odnowienie, diagnostyka i zatrzymanie

Przed próbnym odnowieniem zapisz odcisk CA i numer seryjny certyfikatu
odczytanego z endpointu. Powtórz odczyty po przeładowaniu. Odcisk CA ma
pozostać taki sam, numer seryjny certyfikatu ma się zmienić, a dotychczasowy
klient ma nadal ufać HTTPS. Wyniki wersji TLS, redirectu, HSTS, odnowienia
i progu ważności stanowią lokalny materiał dowodowy G12.

Dla certyfikatu wystawionego starszą wersją skryptu błąd ścisłej weryfikacji
Python `Missing Authority Key Identifier` rozwiązuje `renew` z nowej wersji.
Odnowiony certyfikat ma jawne AKI i SKI oraz korzysta z istniejącego CA.

```sh
sudo openssl x509 -in .local/tls/ca.crt -noout -fingerprint -sha256
sudo python3 deploy/staging_tls.py renew
sudo python3 deploy/staging_tls.py check
staging exec web nginx -t
staging exec web nginx -s reload
```

Certyfikat ładowany przez serwer można odczytać z klienta. W Bash włącz
`pipefail`, żeby błąd połączenia nie wyglądał jak poprawny odczyt.

```bash
set -o pipefail
openssl s_client -connect "$STAGING_IP:443" -servername radh.test \
  -verify_hostname radh.test -verify_return_error -CAfile "$CA" </dev/null |
  openssl x509 -noout -serial -enddate
openssl s_client -connect "$STAGING_IP:443" -servername radh.test \
  -verify_hostname radh.test -verify_return_error -CAfile "$CA" </dev/null |
  openssl x509 -noout -checkend 1209600
```

Dla #124 lokalne polecenie `sudo python3 deploy/staging_tls.py check`
zwraca `0` dla ważności poza progiem, `2` dla ważnego certyfikatu
w progu 14 dni i `1` dla błędu konfiguracji lub nieważnego certyfikatu.
Niezależna sonda może odczytywać certyfikat z HTTPS jak wyżej. Ma wtedy
dostęp wyłącznie do danych publicznych. Test progu na rzeczywistym
krótkotrwałym certyfikacie można powtórzyć bez zmiany certyfikatu VM:

```sh
python3 -m pytest -q tests/test_deploy/test_staging_tls.py::test_init_renew_and_expiry
```

Problemy uruchomieniowe lokalizuj przez `staging ps` (albo `ops ps` dla #124),
`staging logs --tail=80 web backend alice bob mallory` i
`staging run --rm --no-deps web -t`. Przy odmowie odczytu PEM sprawdź
`sudo ls -ldZ .local/tls/server` i `sudo ls -lZ .local/tls/server`.
Przy problemie z zaufaniem porównaj odcisk CA, SAN, zegar VM i klienta
oraz adres `radh.test`. Gdy przypadkowo uruchomisz Compose bez nakładki,
`staging config` i `staging ps` pomogą odróżnić projekty.

```sh
staging down
```

Po zatrzymaniu na VM pozostają certyfikaty, poświadczenia ról i reguły
firewalla. Ponowne uruchomienie może użyć tych samych plików. Staging
dostarcza dowody lokalne. Niezależny odbiór #127/#128 oraz osobny odbiór
publicznej infrastruktury wymagają własnych wyników. Publiczna beta
pozostaje **NO-GO**.

## Odbiór pełnego stagingu

Wariant z monitoringiem i rotacją używa dziewięciu usług. Użyj [etapów odbioru VM](../../deploy/acceptance/README.md).
