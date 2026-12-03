# Dowody Sprintu 7

Testowany `origin/main` to `67079d81a4824aa3fa0739d6b2f1de8ada24848d`.
Próby wykonano 3 grudnia 2026 r. na hoście Fedora i dedykowanej VM Fedora
Server, KVM, 2 vCPU / 4 GiB. Katalog zawiera zredagowane wyniki i dane
agregowane, bez poświadczeń, identyfikatorów sesji i prywatnych parametrów RSA/DH.

- [CI CryptoCore i API](https://github.com/lukasz-strama/radh/actions/runs/47150673218/job/144410926137)
  i [artefakt JUnit](https://github.com/lukasz-strama/radh/actions/runs/47150673218/artifacts/15749980649)
- [CI Chrome](https://github.com/lukasz-strama/radh/actions/runs/47150673262/job/144410929402),
  [artefakt Chrome](https://github.com/lukasz-strama/radh/actions/runs/47150673262/artifacts/15749197048),
  [CI Firefox](https://github.com/lukasz-strama/radh/actions/runs/47150673262/job/144410930131)
  i [artefakt Firefox](https://github.com/lukasz-strama/radh/actions/runs/47150673262/artifacts/15749696227)
- [ASan i UBSan](sanitizers.txt), [próba 1000 cykli loopback](1000-cycles.txt),
  [skan portów](ports.txt), [TLS i HSTS](tls.txt)
- [Protokół Firefox na VM przez HTTPS](ui.txt) i [ostrzeżenie w działającym UI](ui-warning.png)

Szczegółowe artefakty operacyjne na VM są w
`/root/radh-staging/.local/evidence/final-67079d8/`.

## Obciążenie

Ruch HTTPS z pięciu osobnych adresów IPv4 w dedykowanej VM. Każdy klient
wiązał gniazdo do własnego adresu. Nginx przydzielił klientom oddzielne
budżety z domyślnym limiterem 6 create/min/IP, burst 2. Żadna próba
nie zmieniała przekazywania XFF. Po rozgrzewce 20 klientów działało przez
900 s, a 32 klientów przez 300 s. Sesje normal i MITM rozpoczynano grupami,
po czym odczytywano ich stan. Nowe kohorty powstawały z uwzględnieniem limitów.

Peak running to odczyt metryk koordynatora. Liczność aktywnych stanów zmienia
się wraz z zakończeniami wymian i tworzeniem nowych. p95 obejmuje wyłącznie
odpowiedzi 2xx, z nowym połączeniem TLS dla każdego żądania. Zużycie RAM VM to
`MemTotal - MemAvailable`. RSS odczytano z `VmRSS` procesu backendu.
Po dwóch etapach porównano ID kontenerów, PID, restart count, OOM i health.
Surowe dane nie zawierają poświadczeń, identyfikatorów sesji ani wartości K.

- [Wykres obciążenia, p95 i pamięci](load.png)
- [CSV HTTP](load-http.csv), [CSV RSS i stanów](load-memory.csv), [policzone wyniki](load-summary.json)
- [Protokół terminalowy](load.txt), [1000 create/delete](1000-cycles.txt)

- [Alarmy i czasy dostarczenia UTC](alerts.txt)
- [Grupy HIGH/CRITICAL oraz identyfikatory obrazów](cve-and-images.txt)
- [Triage](cve-triage.md), [71 wpisów CVE po wdrożeniu](g20-deployed-cves.tsv),
  [image ID, sumy raportów, zdrowie usług i smoke](g20-deployed.txt),
  [audyt lockfile](package-audit.json)
- [Status prywatnego kanału](private-reporting.txt)

- [Końcowy stan dziewięciu usług](vm-final.txt), [TTL, 413, 429 i końcowy smoke](ttl.txt)
- [Skan aktualnych poświadczeń](secrets.txt), [nagłówki HTTP 504](headers-5xx.txt)
- [Nginx kandydacki i G05](proxy-candidate.txt), [runtime kandydacki](runtime-candidate.txt)
