# Monitoring, alarmy i bezpieczne logi stagingu — #124

Ta instrukcja domyka konfigurację G18/G19, ale nie zastępuje odbioru na VM.
Monitoring jest bezpłatny i nie wysyła danych do zewnętrznej usługi. Prometheus,
Alertmanager, odbiornik alarmów i serwer snapshotu należą do prywatnej sieci Docker
`monitoring` z `internal: true`. Prometheus należy też do sieci `services`.
Żadna z tych czterech usług nie publikuje portu hosta.
Publiczny Nginx blokuje `/internal/`, więc klient nie odczyta metryk backendu.

```text
backend /internal/health/metrics ─┐
                                 ├─> Prometheus ─> Alertmanager ─> alert-receiver ─> journald
host timer ─> metrics.prom ─> ops-metrics ┘
```

Backend publikuje wyłącznie agregaty: klasy tras, klasy statusów, stałe stany
sesji oraz role. Nie ma etykiet `session_id`, tokenu, Idempotency-Key ani IP.
Hostowy kolektor używa `docker ps` z etykietą projektu, wybranych pól
`docker inspect`, `docker stats` i `openssl x509`. Atomowo zapisuje plik
`0640 root:10001`. Katalog `2750 root:10001` zapewnia dziedziczenie grupy
bez dodawania grupy do systemu ani przyznawania capability procesowi kolektora.
Kontenery dostają wyłącznie jego read-only bind; nie montują `docker.sock`,
`/proc`, katalogu Dockera ani prywatnych plików TLS.

## Instalacja na dedykowanej VM

Repozytorium stagingowe umieść w `/opt/radh`. Jeżeli używasz innej ścieżki,
zmień `RADH_REPOSITORY` w kopii jednostki i odpowiednio przejrzyj
`ProtectHome`; nie wyłączaj sandboxingu bez oceny ryzyka.

```sh
sudo install -d -o root -g 10001 -m 2750 /var/lib/radh-monitoring
sudo chmod 2750 /var/lib/radh-monitoring
sudo install -d -o root -g systemd-journal -m 2755 /var/log/journal
sudo install -D -o root -g root -m 0644 deploy/journald-radh.conf \
  /etc/systemd/journald.conf.d/radh-retention.conf
sudo systemctl restart systemd-journald
sudo install -o root -g root -m 0644 deploy/systemd/radh-monitoring-metrics.service \
  /etc/systemd/system/radh-monitoring-metrics.service
sudo install -o root -g root -m 0644 deploy/systemd/radh-monitoring-metrics.timer \
  /etc/systemd/system/radh-monitoring-metrics.timer
sudo systemctl daemon-reload
sudo systemctl enable --now radh-monitoring-metrics.timer
sudo systemctl start radh-monitoring-metrics.service
```

Kolektor hosta wymaga root wyłącznie do odczytu stanu lokalnego Dockera,
systemu plików logów i certyfikatu. Jednostka ma puste capability bounding set,
brak sieci IP, chroniony system plików i zapis tylko do katalogu metryk.
Nie dodawaj użytkownika aplikacji ani kontenerów do grupy `docker`.

Uruchamiaj staging zawsze z nakładką monitoringu:

```sh
ops() { sudo docker compose --env-file .env.staging \
  -f compose.yaml -f compose.staging.yaml -f compose.monitoring.yaml "$@"; }
ops config --quiet
ops build
ops up -d --wait
ops ps
ops exec prometheus promtool check config /etc/prometheus/prometheus.yml
ops exec prometheus promtool check rules /etc/prometheus/alerts.yml
ops exec prometheus promtool test rules /etc/prometheus/alerts.test.yml
```

Oczekuj dziewięciu usług. `docker compose config` nie może zawierać `ports` dla
Prometheusa, Alertmanagera, `ops-metrics` ani `alert-receiver`. Jedynymi portami
hosta pozostają prywatne 80/443 usługi `web`. Sprawdź również:

```sh
sudo systemctl is-active radh-monitoring-metrics.timer
sudo systemctl status radh-monitoring-metrics.service --no-pager
sudo stat -c '%U:%G %a %n' /var/lib/radh-monitoring /var/lib/radh-monitoring/metrics.prom
ops exec prometheus wget -qO- http://127.0.0.1:9090/api/v1/targets
ops exec prometheus wget -qO- http://127.0.0.1:9090/api/v1/rules
```

## Kontrolowane alarmy G18

Przed próbą otwórz drugą konsolę operatora:

```sh
ops logs -f --since 1m alert-receiver
```

Awaria roli nie zatrzymuje pozostałych usług. Po wygaśnięciu lease i `for: 30s`
odbiornik ma zapisać `RadhRoleUnavailable`, `critical` i nazwę roli, ale żadnego
ID, IP ani sekretu:

```sh
ops stop alice
sleep 50
ops logs --since 2m alert-receiver
ops start alice
ops up -d --wait alice
```

Canary logów wysyła unikalne znaczniki jako Bearer, Idempotency-Key oraz pola
matematyczne, uzbraja jednorazowe 5xx wyłącznie na loopbacku backendu, czeka na
alarm i przegląda logi wszystkich usług. Nie drukuje wartości canary ani tokenów
ról. Użyj publicznego certyfikatu CA skopiowanego zgodnie z instrukcją stagingu:

```sh
sudo python3 deploy/audit_logs.py --repository /opt/radh \
  --ca-file /tmp/radh-staging-ca.crt --staging-ip "$STAGING_IP"
ops logs --since 2m alert-receiver | grep RadhHttp5xx
```

`STAGING_IP` to prywatny adres VM. Canary łączy się z podanym adresem,
sprawdza nazwę `radh.test` i weryfikuje zaufanie do wskazanego CA.

Brak `RadhHttp5xx` w odbiorniku, wyciek wykryty przez skrypt albo brak
`resolved` po powrocie usługi oznacza niezaliczony odbiór. Zapisz czas, SHA,
osobę odbierającą i zredagowany fragment logu alarmu.

## TLS, zasoby i retencja

Reguła `RadhTlsExpiresSoon` używa dokładnie 1 209 600 s (14 dni). `promtool`
sprawdza granicę syntetycznie. Na VM potwierdź także rzeczywisty certyfikat przez
`deploy/staging_tls.py check`. Odbiór end-to-end wykonaj na tymczasowym,
jednodniowym certyfikacie przekazanym kolektorowi przez `--certificate`, przy
zatrzymanym timerze; nie podmieniaj certyfikatu serwowanego przez Nginx. Po
otrzymaniu alarmu natychmiast uruchom zwykły snapshot i timer. Nie zapisuj ani
nie archiwizuj tymczasowego klucza.

Alarmy zasobów obejmują CPU i pamięć hosta/kontenerów, niedostępne lub unhealthy
kontenery, mniej niż 15% miejsca na systemie plików logów oraz snapshot starszy
niż 60 s. Kolektor nie używa identyfikatorów kontenerów jako etykiet — tylko
zamkniętej listy nazw usług.

Logi wszystkich dziewięciu usług trafiają do hostowego journald. Konfiguracja
ustawia `MaxRetentionSec=7day`, limit 512 MiB i kompresję. Prometheus ma
retencję `7d` i limit TSDB 1 GB, Alertmanager `168h`. Dostęp do journala oraz
`/var/lib/radh-monitoring` ogranicz do operatorów hosta. Zweryfikuj efektywną
konfigurację i zajętość:

```sh
systemd-analyze cat-config systemd/journald.conf
sudo journalctl --disk-usage
ops exec prometheus wget -qO- http://127.0.0.1:9090/api/v1/status/flags
```

Nginx access log zapisuje wyłącznie UTC, metodę, status i czas. Nie zapisuje URI,
IP, query, body ani nagłówków. `error_log` idzie do journald i jest objęty canary.
APM nie jest skonfigurowane; jego późniejsze dodanie wymaga rozszerzenia audytu
G19 przed uruchomieniem. Nie włączaj debug logów ani access logu Uvicorna.

## Reakcja i ograniczenia

Operator potwierdza alarm, sprawdza `ops ps`, cele Prometheusa i bezpieczne logi.
Nie wykonuje env dump, inspect z wartościami środowiska ani kopiowania pełnych
logów do publicznego issue. Token roli rotuje zgodnie z osobną instrukcją, jeśli
istnieje podejrzenie wycieku. Monitoring jest pojedynczym stosem na tej samej VM;
awaria całego hosta wymaga zewnętrznego nadzoru operatora i pozostaje ograniczeniem.
Nie deklarować publicznego GO bez wypełnionego pakietu QA i release gate.

## Odbiór razem z wydaniem

Kandydat z Prometheusem 3.16 używa wolumenu `prometheus-data-v316`. Przy pierwszym
wdrożeniu nowa instancja zacznie zbierać metryki do własnego TSDB. Dotychczasowy
`prometheus-data` zachowuje historię i pozostaje powiązany z poprzednim zestawem.
Przy odtwarzaniu poprzedniego zestawu użyj zgodnego checkoutu i jego manifestu,
żeby wrócić do poprzedniego wolumenu. Kontrole zgodności nadal wymagają etykiety
obrazu zgodnej z zestawem. Migracja danych pomiędzy wolumenami wymaga osobnego
odbioru.

[Skrypty operatorskie](../../deploy/acceptance/README.md) automatyzują przygotowanie hosta, wdrożenie, cele Prometheusa i kontrolowane alarmy. Prometheus korzysta z sieci `monitoring` i `services`, żeby odczytać prywatne metryki backendu.
