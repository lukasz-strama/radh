# Wersje stagingu, aktualizacja i rollback

Procedura działa na dedykowanej VM #119 z działającą zaporą, plikami tokenów
ról i certyfikatem dla `radh.test`. Używa projektu Compose `radh-staging` i
pięciu usług aplikacji. Flaga `--monitoring` wybiera dziewięć usług z
`compose.monitoring.yaml`. Pozostałe polecenia z tej instrukcji, w tym
eksport i import, wymagają tej samej flagi dla wersji monitoringowej.
Zaplanuj przerwę. Wymiana kontenerów odtwarza backend
i usuwa sesje z pamięci. Przeprowadzaj operacje w tym samym katalogu repozytorium
na VM, z tego samego lokalnego Docker Engine.

## Identyfikacja wersji

`deploy.release build` buduje jeden obraz `radh-runtime:<wersja>` dla backendu
i trzech węzłów oraz `radh-web:<wersja>` z targetu `staging` dla Nginx z TLS.
Narzędzie wymaga czystego drzewa Git i odmawia nadpisania istniejącego manifestu
lub tagu. Jeżeli budowanie przerwie się po zapisaniu jednego obrazu, wybierz nową
wersję i pozostaw wcześniej zatwierdzoną parę.

Manifest `.local/releases/<wersja>.json` w schemacie 2 zapisuje wariant,
mapowanie wszystkich usług na obrazy, digesty Prometheusa i Alertmanagera
oraz SHA-256 czterech plików konfiguracji monitoringu. Stary schemat sprzed
rotacji tokenów jest odrzucany z instrukcją zbudowania nowego zestawu.
Manifest zawiera też identyfikator wydania, pełny
Git SHA, czas rozpoczęcia budowy UTC, platformę, przypięte referencje baz,
referencje i lokalne image ID obu obrazów oraz SHA-256 znormalizowanego modelu
uruchomieniowego Compose. Każdy obraz otrzymuje te same metadane OCI wersji,
rewizji i czasu oraz własną etykietę wariantu. Lokalny image ID pochodzi z
`docker image inspect`. Klasyczny magazyn obrazów używa skrótu konfiguracji,
a magazyn containerd skrótu manifestu lub indeksu OCI. `repo_digests`
przechowuje znane skróty manifestów
rejestrowych i może być pustą listą. Digest obrazu bazowego wskazuje indeks
wieloplatformowy. Żadna z tych wartości nie zastępuje Git SHA.

Rollback akceptuje bieżący model Compose tylko wtedy, gdy zgadza się z zapisanym
odciskiem. Odcisk pomija referencje obrazów, instrukcje budowania i sekcje
szablonów `x-*`. Rozwinięte ustawienia usług pozostają objęte kontrolą.
Starsze manifesty z odciskiem uwzględniającym szablony można zweryfikować
przy użyciu tagu ich własnego wydania. Projekt, sieci, porty, zmienne, limity, ścieżki mountów i opt-in
diagnostyki uczestniczą w porównaniu. Treść plików sekretów i TLS nie jest
odczytywana przez narzędzie wydaniowe. Zmiana zawartości tych plików w tym samym
miejscu pozostaje zgodna z rollbackiem. Przy zmianie katalogu checkoutu lub
modelu Compose użyj aktualnie zatwierdzonej, zgodnej konfiguracji. Jeśli nie da
się jej bezpiecznie przywrócić, operator musi użyć kompatybilnego wydania.
Uzgodnij zmianę modelu przed aktualizacją, sprawdzając dostępność ścieżki powrotu.

## Budowanie i wdrażanie na VM

Po przygotowaniu VM zgodnie z [instrukcją stagingu](staging.md) wykonaj na jej
konsoli poniższy blok. Oczekiwane narzędzia to Docker Engine, Compose ≥ 2.24.4
oraz Python ≥ 3.11. Użyj publicznej części lokalnego CA.

```sh
cd ~/radh-staging
git status --short
git rev-parse HEAD
sudo docker version
sudo docker compose version
sudo systemctl is-active radh-staging-firewall.service
sudo python3 deploy/staging_tls.py check
sudo python3 -m deploy.release build rc-a
sudo python3 -m deploy.release --ca-file .local/tls/ca.crt deploy rc-a
sudo python3 deploy/verify_runtime.py --variant staging --env-file .env.staging \
  --report .local/releases/rc-a-inspect.json
sudo python3 -m deploy.release export rc-a
```

`deploy` sprawdza model Compose, ID i metadane obu lokalnych obrazów przed
uruchomieniem. Compose odtwarza wszystkie pięć usług, czeka na healthchecki
i używa `--no-build --pull never`. Następnie narzędzie czyta rzeczywisty
`docker inspect`, porównuje pięć uruchomionych image ID z manifestem i
wykonuje pełny smoke przez HTTPS. Po zaliczeniu zapisuje
`.local/releases/<wersja>.verified.json` z odciskiem manifestu, rzeczywistymi
image ID, wynikiem każdej kontroli i wynikiem smoke. Operacje skryptu są
serializowane przez lokalną blokadę. W trakcie pracy nie używaj równolegle
`docker tag`, `compose up` ani innego narzędzia zmieniającego ten projekt.
[Opcje Docker Compose up](https://docs.docker.com/reference/cli/docker/compose/up/)

Kontrole runtime obejmują UID/GID `101:101` dla web oraz `10001:10001`
dla pozostałych usług, capabilities, no-new-privileges, read-only, tmpfs,
namespace, pamięć, CPU, PID, porty, sieci i zdrowie usług. Wymagane ścieżki
bind mountów to sześć slotów bieżących i poprzednich tokenów łącznie dla backendu,
po jednym bieżącym pliku dla węzłów oraz katalog certyfikatu serwera i
konfiguracji HSTS dla web. CA prywatne pozostaje na VM poza tym katalogiem.
Raport pokazuje wyniki i image ID. Surowe środowisko kontenerów, zawartość plików
i poświadczenia pozostają poza raportem. Przy błędzie Dockera sprawdź dostęp do
lokalnego socketu i na VM odczytaj status przez `docker compose ps` z poniższymi
flagami.

### Wariant z monitoringiem

`build --monitoring` pobiera przypięte obrazy Prometheusa i Alertmanagera
jawnie podczas przygotowania. Lokalne tagi zestawu przenoszą te same obrazy
w archiwum i pozwalają uruchomić Compose z `--pull never` po imporcie.
`ops-metrics` i `alert-receiver` współdzielą obraz runtime. Po runtime i smoke
sprawdzane są prywatne cele Prometheusa, serie metryk i aktualność snapshotu.
Dopiero po tym powstaje potwierdzenie wersji.

Wolumen danych Prometheusa pozostaje na miejscu. Wymagana jest etykieta
zgodności z przypiętym obrazem Prometheusa. Wcześniejszy wolumen bez tej
etykiety lub z innym obrazem wymaga uzgodnionej migracji danych. Automatyczny
rollback odmawia pracy w takim przypadku, przy zmianie polityki Compose lub
przy zmianie treści konfiguracji monitoringu. Journald, konfiguracja hosta,
firewall, jednostki i timer kolektora, aktualne sloty rotacji i TLS pozostają
po stronie operatora. Archiwum zawiera wyłącznie obrazy.

[Jedna komenda na etap odbioru na VM](../../deploy/acceptance/README.md).

## Próba A → B → A i sesje

1. Wdróż i wyeksportuj A. Zapisz manifest, raport i sumę archiwum. W
   przeglądarce z zaufanym CA otwórz klasyczne DH i zachowaj otwartą kartę z
   własną sesją.
2. Przełącz to samo repozytorium na podpisany commit B zawierający rzeczywistą
   zmianę zawartości co najmniej jednego obrazu i kompatybilny model Compose.
   Git SHA, tagi i image ID obu zestawów zapisz w protokole. Samo ponowne
   tagowanie lub zmiana metadanych nie wystarczą jako próba aktualizacji.
   Gdy celem jest wyłącznie próba operatorska, możesz zbudować B z lokalnego
   commita na VM. Dodaj tekstowe pliki kontrolne do `backend/` i `frontend/public/`.
   Po aktualizacji sprawdź ich obecność w obu uruchomionych obrazach, a po
   rollbacku ich brak. Taki commit pozostaje lokalnym artefaktem próby.
3. Po wdrożeniu B wróć do karty. Zapisz komunikat „Serwer uruchomił się
   ponownie. Rozpocznij nową sesję.” i utwórz nową sesję. Powtórz próbę po
   rollbacku. Przy aktywnej sesji kontrolnej skrypt sprawdza zmianę epoki,
   odrzucenie starego poświadczenia z kodem 404 i wykonuje smoke z nowymi
   sesjami. Po niedostępności poprzedniego koordynatora wpisze `NOT RUN` dla
   próby starej sesji i wykona dalsze kontrole przywróconej wersji.

```sh
# Po przejściu na zidentyfikowany, kompatybilny commit B
git status --short
git rev-parse HEAD
sudo python3 -m deploy.release build rc-b
sudo python3 -m deploy.release --ca-file .local/tls/ca.crt deploy rc-b
sudo cp .local/releases/rc-a.verified.json .local/releases/rc-a-before-update.json
sudo cp .local/releases/rc-b.verified.json .local/releases/rc-b-after-update.json

# Także bez dostępu VM do Internetu, gdy obrazy A są lokalne
sudo python3 -m deploy.release --ca-file .local/tls/ca.crt rollback rc-a
sudo cp .local/releases/rc-a.verified.json .local/releases/rc-a-after-rollback.json
sudo docker compose --env-file .env.staging -f compose.yaml -f compose.staging.yaml ps
```

Porównaj kolejno `runtime.images` w raportach z `images.*.id` w manifestach.
Po rollbacku web musi mieć image ID web z A, a backend i trzy role image ID
runtime z A. Zachowaj oba potwierdzenia dla A, ponieważ każde ponowne pozytywne
wdrożenie aktualizuje bieżące potwierdzenie wersji. Certyfikat, CA, aktualne
tokeny, sieci i firewall zostają na VM. Utracone sesje pozostają utracone.
Zmiana wartości `RADH_DIAGNOSTICS` zmienia model. Próbę A → B → A wykonaj z
jedną ustaloną wartością, a drugą konfigurację sprawdź w osobnym przebiegu.

Jeśli nowe wdrożenie nie zaliczy kontroli, zachowaj rezultat i przywróć wcześniej
zweryfikowany zestaw. W razie błędu także podczas rollbacku sprawdź dostępność
lokalnej pary obrazów, fingerprint konfiguracji, stan usługi firewalla, ważność
TLS i logi właściwej usługi. Jeśli utrzymanie stagingu narusza izolację, zatrzymaj
go przez `staging down` zgodnie z [instrukcją](staging.md). Zachowaj obrazy do
diagnostyki.

## Eksport i import zweryfikowanej pary

Eksport tworzy archiwum Dockera i plik z SHA-256. Przenieś zaufanym kanałem
cztery pliki. To archiwum obrazów, manifest, aktualne potwierdzenie `verified`
i suma kontrolna. Zarządzaj nimi w prywatnym katalogu `.local/releases/`
z trybem 0700, poza Git i kontekstem budowania. Suma wykrywa zniekształcenie,
a autentyczność manifestu zależy od zaufanego kanału i operatora.

```sh
sudo python3 -m deploy.release export rc-a
# Na docelowej VM, po skopiowaniu czterech plików do .local/releases/
sudo python3 -m deploy.release import rc-a
sudo python3 -m deploy.release --ca-file .local/tls/ca.crt rollback rc-a
```

Import weryfikuje sumę przed `docker image load`. Walidacja sprawdza oba tagi i
image ID oraz zgodność konfiguracji wariantu z indeksem OCI, jeśli archiwum
go zawiera. Po imporcie skrypt ponownie sprawdza lokalne image ID, etykiety OCI
i target staging. Wykrywa próbę nadpisania innego obrazu pod tym
samym tagiem. Na docelowej VM trzeba przygotować aktualne reguły firewalla,
uprawnienia, certyfikaty i tokeny oraz uzyskać ten sam model uruchomieniowy.
Narzędzie nigdy nie zapisuje ich w archiwum obrazów.

## Smoke

Smoke działa przez HTTP loopback oraz HTTPS z nazwą `radh.test`, przypiętym
prywatnym IPv4 i podanym lokalnym CA. Sprawdza allowlistę proxy, RSA liczbowe,
RSA ASCII i UTF-8, klasyczne DH normal/MITM, autoryzację, izolację i cleanup.
W uwierzytelnionym DH oblicza testowy transkrypt i weryfikuje oba podpisy
niezależnie od kodu węzłów. Po podmianie wartości oczekuje negatywnej
weryfikacji, `SIGNATURE_VERIFICATION_FAILED`, braku ACK i diagnostyki K.
Dopuszcza do trzech prób MITM tylko wtedy, gdy poprzednia poprawnie zakończyła
się bez faktycznej podmiany. Próba z rzeczywistą podmianą i błędną reakcją
przerywa test. Obowiązują bieżące limity ruchu.

```sh
python3 deploy/smoke.py --url https://radh.test --staging-ip 192.168.56.20 \
  --ca-file "$HOME/radh-staging-ca.crt"
# Przy RADH_DIAGNOSTICS=1 na VM dopisz --diagnostics.
```

## Podstawy obrazów, SBOM i triage G20

Obsługiwane platformy obrazów to `linux/amd64` i `linux/arm64`.

| Baza | Digest indeksu SHA-256 |
| --- | --- |
| Python 3.12.16 slim bookworm | `44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64` |
| Node 22.23.5 bookworm slim | `be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb` |
| Nginx 1.30.6 alpine3.24 | `901e593c95dc85f5a729f5765516321366ef4ac401821431d408897e95287d0a` |
| Prometheus v3.5.0 | `63805ebb8d2b3920190daf1cb14a60871b16fd38bed42b857a3182bc621f4996` |
| Alertmanager v0.28.1 | `27c475db5fb156cab31d5c18a4251ac7ed567746a2483ff264516437a39b15ba` |

Wartości potwierdzono 2026-12-03 w Docker Hub przez odczyt indeksu z API
rejestru, porównanie jego SHA-256 z `Docker-Content-Digest` i sprawdzenie
platform `linux/amd64` oraz `linux/arm64`. Przy aktualizacji odczytaj indeks
każdego nowego tagu poleceniem `docker buildx imagetools inspect <image:tag>`.
Potwierdź wydawcę, platformy i digest indeksu, zmień tag i digest razem w
Dockerfile, przejdź review i zbuduj oraz przeskanuj nową parę. Python builder i
runtime korzystają z identycznej bazy. Referencje `FROM` są zapisane bezpośrednio
w plikach. Argumenty budowania służą wyłącznie do metadanych OCI. Utrzymuj
istniejące lockfile. Zmienne repozytoria APT, dostępność indeksów pakietów i
czas budowania ograniczają reprodukowalność bitową.
[Docker Buildx imagetools inspect](https://docs.docker.com/reference/cli/docker/buildx/imagetools/inspect/)

Na hoście QA zaimportuj i sprawdź zestaw w lokalnym Dockerze. Poniżej
przykład dla wariantu z monitoringiem. Wariant podstawowy skanuje wyłącznie
`runtime` i `web`. Automatyczny etap `scan` zapisuje także Git SHA, ID i datę
bazy na potrzeby triage.
Jako operator zapewnij Trivy aktualną bazę podatności i dostęp do Dockera.
Zachowaj datę, wersje narzędzi, manifest, surowe raporty i uzasadnienie triage.

```sh
# W powłoce z dostępem do obrazu i manifestu, w katalogu RADH
evidence=.local/releases
version=rc-a
for kind in runtime web prometheus alertmanager; do
  image_id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["images"][sys.argv[2]]["id"])' \
    "$evidence/$version.json" "$kind") || exit 1
  trivy image --image-src docker --format cyclonedx \
    --output "$evidence/$version-$kind-sbom.json" "$image_id"
  trivy image --image-src docker --scanners vuln --severity HIGH,CRITICAL \
    --exit-code 1 --format json --output "$evidence/$version-$kind-cve.json" "$image_id"
  printf '%s: kod skanu CVE %s\n' "$kind" "$?"
done
trivy --version > "$evidence/$version-trivy-version.txt"
```

Zanotuj kod wyjścia każdego skanu. HIGH/CRITICAL wymagają triage z oceną
osiągalności według G20. Lokalny raport i skany są materiałem wejściowym dla
niezależnego odbioru QA #128. G16 wymaga faktycznego inspect pięciu kontenerów,
G20 aktualnych raportów dla tych samych obrazów, a G23 próby A → B → A z
potwierdzeniem utraty sesji w przeglądarce. Status bety publicznej pozostaje
NO-GO. Odbiór stagingu jest osobnym krokiem.
[Trivy i obrazy kontenerów](https://trivy.dev/docs/latest/target/container_image/)
