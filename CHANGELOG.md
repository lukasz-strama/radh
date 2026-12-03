# Historia zmian

## v1.0.0 — wydanie akademickie (2026-12-03)

- CryptoCore C11: edukacyjne RSA (generowanie kluczy, szyfrowanie,
  deszyfrowanie, podpisy i weryfikacja) oraz Diffie–Hellman.
- Wielosesyjny koordynator i niezależne procesy Alice, Boba i Mallory;
  klasyczna wymiana, MITM i demonstracja wykrycia podmiany przez podpisany DH.
- Interfejs React i API v2, izolacja sesji, autoryzacja właściciela, limity,
  idempotencja, TTL i kontrolowane błędy.
- Lokalny staging HTTPS, dziewięć usług z monitoringiem, rotacja tokenów,
  wersjonowane obrazy, audyt kontenerów i rollback.
- Odbiór stagingowy: [25 Release Gates](docs/qa/final-release-gates.md),
  [9 kryteriów DoD](docs/qa/final-definition-of-done.md),
  [wyniki Sprintu 7](docs/qa/sprint7-review.md).

**Zakres wydania:** aplikacja akademicka. GO — STAGING, NO-GO — PUBLIC.
Kryptografia jest 32-bitowa i edukacyjna; textbook RSA nie chroni danych.
Skan wdrożonych obrazów wykazał 71 HIGH i 0 CRITICAL. Ocena redukcji ryzyka
została zaakceptowana przez PO wyłącznie dla lokalnego stagingu według
informacji przekazanej przez Technical Leada.

Nie dodano nowej licencji. Warunki dalszej dystrybucji wymagają odrębnego
uzgodnienia zespołu.
