# Końcowy odbiór Definition of Done RADH

Odbiór techniczny przygotowano dla [#127](https://github.com/lukasz-strama/radh/issues/127)
i [#132](https://github.com/lukasz-strama/radh/issues/132). Testowany kod to
`67079d81a4824aa3fa0739d6b2f1de8ada24848d`. Data pomiarów 2026-12-03.
Skrót `67079d8` w tabeli oznacza wyłącznie powyższy SHA.

| # | Kryterium | Wynik | Dowód | SHA | Środowisko | Data | Reviewer |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Podstawowe obliczenia kryptograficzne w C | PASS | 2/2 CTest z ASan, UBSan i LeakSanitizer. Regresja API i ABI korzysta z rzeczywistej biblioteki C. [Dowody](evidence/sprint7/README.md) | 67079d8 | Fedora, CI | 2026-12-03 | Wiktoria, PR #140 |
| 2 | Prywatne parametry pozostają lokalne | PASS | Testy publicznych widoków i sesji bez diagnostyki, test podpisanego MITM bez K po odrzuceniu oraz testy lokalności w przeglądarce. K w demonstracji jest dostępne wyłącznie po diagnostycznym opt-in. [CI](https://github.com/lukasz-strama/radh/actions/runs/47150673262) | 67079d8 | Fedora, CI, VM | 2026-12-03 | Wiktoria, PR #140 |
| 3 | Niezależne procesy uczestników | PASS | Audyt trzech kontenerów, odrębne role i mounty oraz testy zastępowania procesu i fencing. [Wyniki bramek](final-release-gates.md) | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| 4 | Zgodność z kontraktem API | PASS | 95 testów backendu, regresja OpenAPI, RSA i kontraktów cyklu życia DH. [#122](issue-122-api-contract-evidence.md) | 67079d8 | Fedora, CI | 2026-12-03 | Wiktoria, PR #140 |
| 5 | Kontrolowana obsługa błędów | PASS | 401/404/410, limity 429/503, odrzucanie zmienionego transkryptu, obsługa restartu w realnej przeglądarce. [Firefox](evidence/sprint7/ui.txt) | 67079d8 | Fedora, CI, VM | 2026-12-03 | Wiktoria, PR #140 |
| 6 | Rzeczywiste zdarzenia protokołu | PASS | Testy rzeczywistych procesów i smoke HTTPS w klasycznym oraz podpisanym DH, RSA liczbowym i tekstowym. [Wyniki bramek](final-release-gates.md) | 67079d8 | Fedora, VM | 2026-12-03 | Wiktoria, PR #140 |
| 7 | Czytelny interfejs | PASS | Chrome i Firefox po 84 testy E2E, macierz 360/390/768/1440 px, BUG-UI-02 bez xfail. Firefox ze stagingu potwierdził komunikat o restarcie i odzyskanie pracy. [CI E2E](https://github.com/lukasz-strama/radh/actions/runs/47150673262) | 67079d8 | CI, Firefox → VM | 2026-12-03 | Wiktoria, PR #140 |
| 8 | Powtarzalna weryfikacja | PASS | CTest, pytest, Vitest, dwa workflowy CI, manifesty obrazów i protokół operacyjny VM. [Indeks artefaktów](evidence/sprint7/README.md) | 67079d8 | Fedora, CI, VM | 2026-12-03 | Wiktoria, PR #140 |
| 9 | Integracja zmian po niezależnym review | PASS | [#133](https://github.com/lukasz-strama/radh/pull/133), [#134](https://github.com/lukasz-strama/radh/pull/134), [#135](https://github.com/lukasz-strama/radh/pull/135), [#136](https://github.com/lukasz-strama/radh/pull/136), [#137](https://github.com/lukasz-strama/radh/pull/137) i [#138](https://github.com/lukasz-strama/radh/pull/138) mają zatwierdzenie. [#139](https://github.com/lukasz-strama/radh/pull/139) i [#113](https://github.com/lukasz-strama/radh/pull/113) nie mają wpisów review. [#109](https://github.com/lukasz-strama/radh/pull/109) ma APPROVED z uwagą o testach. [#110](https://github.com/lukasz-strama/radh/pull/110) ma CHANGES_REQUESTED bez późniejszego APPROVED. To historyczne odstępstwa procesowe; końcowy zintegrowany stan został niezależnie oceniony i zatwierdzony w PR #140. Nie stanowi to retroaktywnego review tych PR-ów. | 67079d8 | GitHub | 2026-12-03 | Wiktoria, PR #140 — odbiór integracji końcowej |

**Końcowy odbiór stagingowy: 9/9 PASS.** Wiktoria zatwierdziła PR #140.
Punkt 9 dotyczy odbioru końcowego zintegrowanego stanu; braków review
wcześniejszych PR #110, #113 i #139 nie przedstawia się jako wykonanych
ani nie przepisuje historii. Akceptację G20/G24/G25 PO przekazał TL poza
GitHubem; nie jest ona przypisana Wiktorii.
CI testowanego `main` jest zielone. Pytest 1661 PASS, 157 SKIP, 0 FAIL,
0 XFAIL. Osobny backend 95 PASS, CTest 2 PASS, Vitest 135 PASS,
Chrome 84 PASS i Firefox 84 PASS. Lokalny pełny pytest osiągnął identyczne
1661 PASS i 157 SKIP. Pominięte lokalnie testy przeglądarkowe uruchomiono
w osobnym CI. Raport i [macierz G01–G25](final-release-gates.md) stanowią
materiał na #127 i do dokumentacji papierowej.
