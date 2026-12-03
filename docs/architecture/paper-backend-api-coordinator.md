# Materiał do dokumentacji papierowej: backend, API i koordynator

Stan na 2026-12-03, przygotowany w ramach #122 dla Michała. Tekst opisuje
implementację RADH v1.0.0 i może zostać włączony do dokumentacji projektowej.

## Backend

Backend RADH jest aplikacją FastAPI, która oddziela warstwę HTTP i walidację
od operacji kryptograficznych. Obliczenia RSA i Diffiego–Hellmana wykonuje
biblioteka CryptoCore napisana w C i ładowana przez `ctypes`. Modele Pydantic
wymuszają ścisłe typy, zakres `uint32` i zakaz dodatkowych pól. Błędy mają
jednolity format `{error:{code,message}}`; szczegóły ABI, tracebacki i sekrety
nie są zwracane klientowi.

Kosztowne operacje przechodzą przez ograniczoną kolejkę: domyślnie dwa zadania
CryptoCore mogą trwać równocześnie, a osiem czekać. Warstwa wejściowa ogranicza
body do 4096 bajtów, rozmiar odpowiedzi do 131072 bajtów oraz stosuje osobne
limitery dla tworzenia sesji, operacji RSA/DH, tekstowego RSA, losowania
parametrów, odczytów publicznych i transportu węzłów. Odpowiedzi API są
oznaczone `Cache-Control: no-store`.

## API

Publiczne endpointy demonstracyjne obejmują szyfrowanie i deszyfrowanie RSA
dla liczby i UTF-8, generowanie pary kluczy, losowanie parametrów RSA/DH oraz
matematyczną wymianę DH. Jest to edukacyjne, 32-bitowe textbook RSA bez paddingu;
nie służy do ochrony rzeczywistych danych. `private_exponent=0` w obu endpointach
deszyfrowania zwraca HTTP 422, kod `INVALID_EXPONENT` i komunikat odnoszący się
do wykładnika prywatnego.

API sesji DH v2 rozdziela klienta publicznego od transportu wewnętrznego.
Utworzenie sesji wymaga `Idempotency-Key` i bieżącego `X-Backend-Epoch`, po czym
jednorazowo zwraca losowy token właściciela. Odczyt, start, anulowanie, usunięcie,
zdarzenia i diagnostyka wymagają tego tokenu. Token innej sesji daje 404, aby nie
ujawniać istnienia rekordu. Wewnętrzne endpointy wiadomości, ACK, przechwyceń,
podpisów i diagnostyki wymagają osobnych poświadczeń ról Alice, Bob lub Mallory,
bieżącego epoch i identyfikatora instancji.

Pełna tabela pól, odpowiedzi i kodów błędów znajduje się w sekcji 6
`docs/architecture/multi-session.md`. Schemat OpenAPI jest generowany z tych
samych modeli, ale na publicznym proxy endpointy dokumentacyjne pozostają
zablokowane.

## Koordynator

Koordynator utrzymuje odseparowany rekord każdej sesji, jej stan protokołu,
zdarzenia, przypisania procesów i krótkotrwałe dane diagnostyczne. Obsługuje
scenariusz klasyczny, MITM oraz wariant uwierzytelniony podpisami RSA transkryptu.
Operacje powtarzalne są idempotentne: identyczny retry zwraca istniejący wynik,
a zmiana treści pod tym samym identyfikatorem kończy się kontrolowanym konfliktem.

Stan jest ograniczony: maksymalnie 128 rekordów, 32 sesje `running`, 256
tombstone, 128 wpisów cache retry i 4096 bucketów limitera. Sesja utworzona ma
TTL 120 s, maksymalny wiek sesji wynosi 600 s, retencja rekordu terminalnego
300 s, a tombstone 600 s. Cleanup korzysta z zegara monotonicznego i usuwa
dane klucza wspólnego po wygaśnięciu. Epoch backendu oraz lease instancji węzła
zapobiegają zapisom ze starego procesu po restarcie.

## Weryfikacja

Automatyczne testy obejmują izolację właścicieli i ról, cykl TTL, idempotencję
i wyścigi, limity pojemności, kolejki i szybkości oraz 100 retry w oddzielnej
konfiguracji testowej. Indeks dowodów znajduje się w
`docs/qa/issue-122-api-contract-evidence.md`. Wynik lokalny lub CI jest dowodem
implementacji, ale nie zastępuje testów stagingowych i nie stanowi publicznego GO.
