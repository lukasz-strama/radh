# Odbiór wdrożenia na dedykowanej VM

Uruchamiaj jako root z katalogu checkoutu gałęzi PR #139. Zachowaj
konfigurację sieci, firewalla, `.env.staging` i TLS z istniejącej VM.
Użyj nowych nazw wydań, ponieważ stare manifesty sprzed #137 mają inny schemat.

Całą próbę można uruchomić jednym poleceniem. Po jednym potwierdzeniu skrypt
przechodzi do kolejnego etapu dopiero po zaliczeniu poprzedniego i zbiera
dostępne dowody także przy błędzie.

```bash
bash deploy/acceptance/run-acceptance.sh all rc-monitor-a rc-monitor-b
```

W razie potrzeby wykonuj etapy osobno, zachowując ich kolejność.

```bash
export RADH_EVIDENCE=$(date -u +%Y%m%dT%H%M%SZ)
runner=deploy/acceptance/run-acceptance.sh
bash "$runner" preflight
bash "$runner" deploy rc-monitor-a --setup-host
bash "$runner" prepare-b rc-monitor-a rc-monitor-b
bash "$runner" rollback rc-monitor-a rc-monitor-b
bash "$runner" rotation rc-monitor-a
bash "$runner" monitoring rc-monitor-a --faults
bash "$runner" scan rc-monitor-a
bash "$runner" collect
```

| Etap | Wymagania i działanie |
| --- | --- |
| `preflight` | Odczytuje stan VM, Compose, zapory, plików i narzędzi. Wypisuje brakujące obrazy oraz elementy do przygotowania. |
| `deploy WERSJA [--setup-host]` | Inicjalizuje brakujące pliki ról, buduje zestaw i odtwarza dziewięć usług. Opcja `--setup-host` po potwierdzeniu instaluje jednostki kolektora, konfiguruje journald, etykietuje snapshot SELinux i uruchamia timer. Pomiń ją, jeśli host ma już tę konfigurację. |
| `prepare-b A B` | Tworzy lokalny testowy commit z dwoma plikami kontrolnymi, buduje obrazy B, wraca do checkoutu A. Używa zwykłej konfiguracji podpisów Git na VM. |
| `rollback A B` | Po potwierdzeniu odtwarza A, B i ponownie A. Wymaga odrębnych warstw aplikacji, sprawdza dowody utraty sesji, zachowanie plików poświadczeń i TLS, stan wolumenu i historyczną próbkę Prometheusa. |
| `rotation WERSJA` | Po potwierdzeniu rotuje wszystkie role. Sprawdza grace, wygaśnięcie, odwołanie, PID i epokę, izolację i fragment logów w pamięci. Raportuje brak bezpośredniego odczytu `instance_id`. |
| `monitoring WERSJA [--faults]` | Sprawdza prywatne cele, metryki, promtool i journald. Opcja `--faults` po potwierdzeniu zatrzymuje na chwilę Alice, wywołuje canary 5xx i próbę alarmu certyfikatu przez tymczasowy snapshot. |
| `scan WERSJA` | Pobiera aktualną bazę Trivy, generuje cztery SBOM i cztery raporty CVE. HIGH/CRITICAL wymagają triage. Brak Trivy daje NOT RUN i kod 3. |
| `collect` | Generuje `summary.md` oraz `qa-evidence.tar.gz` z dozwolonych raportów. |

Etapy deploy i rollback odtwarzają backend i kończą ulotne sesje. Otwórz
sesję przed aktualizacją i przed rollbackiem w osobnej próbie operatorskiej,
sprawdź komunikat UI i możliwość utworzenia nowej sesji. Potwierdź także
faktyczne odebranie kontrolowanych alarmów. Weryfikacja bezpośredniego
`instance_id`, pełne G10/G14 i niezależna ocena pozostają w planie QA.
Zachowaj jeden `RADH_EVIDENCE` dla wszystkich etapów. Po przerwaniu próby
odczytaj zapisane statusy i możesz ponowić poszczególne etapy. Do QA przekaż
wyłącznie `.local/evidence/$RADH_EVIDENCE/qa-evidence.tar.gz` i ręczne
potwierdzenia z checklist #123/#124. Cache skanera pozostaje poza archiwum.

Brak Trivy na Fedora x86_64. Operator może pobrać i zainstalować oficjalny
pakiet RPM po sprawdzeniu wydania i checksumy. [Instrukcja Trivy](https://trivy.dev/docs/latest/getting-started/installation/)

```sh
trivy_version=0.77.0
trivy_rpm="trivy_${trivy_version}_Linux-64bit.rpm"
trivy_release="https://github.com/aquasecurity/trivy/releases/download/v${trivy_version}"
cd "$(mktemp -d)"
curl -fSLO "$trivy_release/$trivy_rpm"
curl -fSLO "$trivy_release/trivy_${trivy_version}_checksums.txt"
awk -v file="$trivy_rpm" '$2 == file { print }' "trivy_${trivy_version}_checksums.txt" | sha256sum --check
sudo dnf install "./$trivy_rpm"
```
