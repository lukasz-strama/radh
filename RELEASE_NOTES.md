# RADH v1.0.0 — wydanie akademickie

RADH jest edukacyjnym demonstratorem RSA i Diffiego–Hellmana. Wydanie
obejmuje aplikację i powtarzalny lokalny staging; **nie oznacza publicznego
uruchomienia usługi**. Decyzja: **GO — STAGING, NO-GO — PUBLIC**.

## Funkcje

- RSA w CryptoCore C11: generowanie kluczy, szyfrowanie i deszyfrowanie
  liczb oraz tekstu, edukacyjne podpisy i ich weryfikacja.
- Klasyczny DH normal/MITM oraz uwierzytelniony DH pokazujący wykrycie
  podmiany wartości publicznych.
- Wielosesyjny koordynator, niezależne procesy Alice/Bob/Mallory, API v2,
  interfejs React i ograniczenia dostępu do sesji.
- Staging HTTPS na VM, monitoring, rotacja tokenów ról, audyt kontenerów,
  wersjonowane obrazy i przećwiczony rollback.

## Odbiór

- [Release Gates: 25/25 PASS dla stagingu](https://github.com/lukasz-strama/radh/blob/v1.0.0/docs/qa/final-release-gates.md).
- [Definition of Done: 9/9 dla końcowego zintegrowanego stanu](https://github.com/lukasz-strama/radh/blob/v1.0.0/docs/qa/final-definition-of-done.md).
- [Sprint Review i źródłowe wyniki](https://github.com/lukasz-strama/radh/blob/v1.0.0/docs/qa/sprint7-review.md).
- [PR #140](https://github.com/lukasz-strama/radh/pull/140) zatwierdzony przez
  Wiktorię; [CI PR #140](https://github.com/lukasz-strama/radh/actions/runs/47174700950)
  zakończone sukcesem. Akceptację G20, G24 i G25 PO przekazał Technical Lead
  jako decyzję spoza GitHuba.

Na VM 2 vCPU/4 GiB przeprowadzono 328 ukończonych wymian i 328 prób odczytu
cudzej sesji zakończonych 404, bez naruszenia izolacji. p95 poprawnych żądań
wyniosło 53,042 ms dla 20 sesji/15 min i 57,307 ms dla 32 sesji/5 min.
1000 cykli create/delete zakończyło się w 4,3 s, przy wzroście RSS 432 KiB.
Maksymalny RSS backendu wyniósł 57,074 MiB przy limicie 512 MiB.
Rotacja trzech ról, alarmy i rollback A → B → A przeszły. CTest z ASan,
UBSan i LeakSanitizer: 2/2. Po aktualizacji czterech obrazów dziewięć usług
było healthy; audyt i smoke HTTPS przeszły.

## Bezpieczeństwo i ograniczenia

Skan czterech uruchomionych obrazów: **71 HIGH, 0 CRITICAL** (wcześniej
312 HIGH i 12 CRITICAL). [Triage 22 CVE](https://github.com/lukasz-strama/radh/blob/v1.0.0/docs/qa/evidence/sprint7/cve-triage.md)
opisuje ocenę ścieżek osiągalności. HIGH nadal znajdują się w obrazach;
PO zaakceptował redukcję ryzyka wyłącznie dla lokalnego stagingu według
informacji przekazanej przez Technical Leada. Publiczna ekspozycja wymaga
osobnego odbioru.

GitHub Private Vulnerability Reporting jest aktywne i opisane w
[SECURITY.md](https://github.com/lukasz-strama/radh/blob/v1.0.0/SECURITY.md). Brak dowodu próbnego zgłoszenia i jego odbioru
pozostaje jawnym odstępstwem dla stagingu. Historyczne braki review PR #110,
#113 i #139 nie zostały retroaktywnie uzupełnione; końcowy zintegrowany stan
przeszedł niezależny odbiór w PR #140.

Kryptografia jest 32-bitowa i edukacyjna. Textbook RSA bez paddingu oraz
redukcja SHA-256 modulo mały moduł nie zapewniają bezpieczeństwa produkcyjnego.
Nie należy wprowadzać prawdziwych danych, kluczy ani sekretów.

## Uruchomienie i dokumentacja

- [README — wariant lokalny](https://github.com/lukasz-strama/radh/blob/v1.0.0/README.md).
- [Staging HTTPS](https://github.com/lukasz-strama/radh/blob/v1.0.0/docs/architecture/staging.md).
- [Operacje wydaniowe i rollback](https://github.com/lukasz-strama/radh/blob/v1.0.0/docs/architecture/release-operations.md).
- [Kanał zgłoszeń](https://github.com/lukasz-strama/radh/blob/v1.0.0/SECURITY.md).

Wymagane są Docker Compose v2, Linux VM dla stagingu, lokalne CA i sekrety
ról wygenerowane zgodnie z dokumentacją. Publiczny VPS, domena i certyfikat
publiczny nie stanowią części tego wydania. Nie dodano nowej licencji bez
uzgodnienia zespołu; warunki dalszej dystrybucji wymagają osobnej decyzji.
