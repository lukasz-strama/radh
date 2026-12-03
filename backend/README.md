# Backend RADH

Backend udostępnia demonstracyjne szyfrowanie RSA i wymianę DH przez FastAPI. Obliczenia są
wykonywane przez bibliotekę CryptoCore napisaną w C, ładowaną przez `ctypes`.
Python nie zawiera zastępczej implementacji RSA ani DH.

> **Uwaga:** jest to edukacyjne, 32-bitowe RSA bez paddingu. Nie używaj go do
> ochrony prawdziwych danych.

## Wielosesyjny koordynator DH (#69)

API v2 i transport internal oraz instrukcja migracji dla węzłów, frontendu i QA
znajdują się w [MULTI_SESSION.md](MULTI_SESSION.md). Koordynator wymaga jednego
workera backendu, tokenów ról i wspólnej migracji klientów #68/#70.
Routery v1 pozostają domyślnie dostępne dla dotychczasowych klientów.
Po wspólnej migracji ustaw `RADH_LEGACY_API_ENABLED=false`, aby wyłączyć
routery sesji i heartbeat v1 oraz objąć demo v1 limitami nowej warstwy HTTP.

## Wymagania

- Python 3.11 lub nowszy,
- CMake 3.20 lub nowszy,
- kompilator obsługujący C11.

## Uruchomienie

Polecenia wykonuj z katalogu głównego repozytorium.

1. Zbuduj CryptoCore:

   ```sh
   cmake -S crypto-core -B crypto-core/build
   cmake --build crypto-core/build
   ```

2. Utwórz środowisko i zainstaluj zależności:

   ```sh
   python3 -m venv backend/.venv
   source backend/.venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install -r backend/requirements.txt
   ```

   W PowerShell aktywacja środowiska wygląda tak:

   ```powershell
   backend\.venv\Scripts\Activate.ps1
   ```

3. Uruchom API:

   ```sh
   cd backend
   uvicorn app.main:app --reload
   ```

Dokumentacja interaktywna będzie dostępna pod adresem
<http://127.0.0.1:8000/docs>.

Biblioteka jest domyślnie szukana w `crypto-core/build` oraz w podkatalogach
konfiguracji CMake (`Debug`, `Release`, `RelWithDebInfo`, `MinSizeRel`).
Niestandardową ścieżkę można wskazać zmienną `RADH_CRYPTO_CORE_LIBRARY`:

```sh
export RADH_CRYPTO_CORE_LIBRARY=/pełna/ścieżka/libradh_crypto_core.dylib
```

## Przykładowe żądanie

```sh
curl -X POST http://127.0.0.1:8000/api/v1/rsa/demo/encrypt \
  -H 'Content-Type: application/json' \
  -d '{"message":65,"public_exponent":17,"modulus":3233}'
```

Odpowiedź:

```json
{"ciphertext":2790}
```

Niepoprawne dane zwracają kontrolowany błąd, na przykład:

```json
{
  "error": {
    "code": "MESSAGE_OUT_OF_RANGE",
    "message": "Wiadomość musi być mniejsza od modułu."
  }
}
```

## Deszyfrowanie i tekstowy cykl RSA (#99)

Nowe trasy demonstracyjne:

- `POST /api/v1/rsa/demo/decrypt` przyjmuje `ciphertext`, `private_exponent`
  i `modulus`, a zwraca `message`;
- `POST /api/v1/rsa/demo/text/encrypt` przyjmuje `text`, `public_exponent`
  i `modulus`, a zwraca tablicę `ciphertexts`;
- `POST /api/v1/rsa/demo/text/decrypt` przyjmuje `ciphertexts`,
  `private_exponent` i `modulus`, a zwraca `text`.

Tekst jest kodowany jako UTF-8 i każdy bajt jest przetwarzany osobnym wywołaniem
CryptoCore. Moduł musi być większy od 255, a tekst i tablica szyfrogramów mają
limit 128 elementów/bajtów. Całe żądanie zajmuje jeden slot ograniczonej
kolejki. Trasy tekstowe mają osobny limit 10 żądań/min z burstem 2, a
deszyfrowanie liczbowe korzysta z limitu `crypto` (20 żądań/min, burst 5).
Limity i kolejka obowiązują również w trybie legacy.

Wymagany symbol C i statusy opisuje
[CRYPTOCORE_RSA_DECRYPT.md](CRYPTOCORE_RSA_DECRYPT.md). Bez symbolu nowe
deszyfrowanie zwraca `503`; obecne szyfrowanie liczbowe działa bez zmian.
Textbook RSA jest pozbawione paddingu, 32-bitowe i służy wyłącznie do edukacji.

Kontrakt błędów deszyfrowania:

| Warunek | HTTP | `error.code` | `error.message` |
| --- | ---: | --- | --- |
| `private_exponent == 0` | 422 | `INVALID_EXPONENT` | `Wykładnik prywatny musi być większy od 0.` |
| `modulus < 2` (liczbowy) | 422 | `INVALID_MODULUS` | `Moduł musi być co najmniej równy 2.` |
| `modulus <= 255` (tekstowy) | 422 | `TEXT_MODULUS_TOO_SMALL` | `Moduł RSA dla tekstu musi być większy od 255.` |
| szyfrogram `>= modulus` | 422 | `CIPHERTEXT_OUT_OF_RANGE` | `Szyfrogram musi być mniejszy od modułu.` |
| wynik tekstowy poza zakresem bajtu | 422 | `DECRYPTED_BYTE_OUT_OF_RANGE` | `Odszyfrowana wartość nie jest bajtem.` |
| wynik nie jest poprawnym UTF-8 | 422 | `INVALID_UTF8` | `Odszyfrowane bajty nie tworzą poprawnego UTF-8.` |

Pola są wymagane i mają ścisły typ `uint32`; błąd schematu zwraca
`422 INVALID_REQUEST`. Pełna macierz tras, statusów i modeli znajduje się w
[kontrakcie architektury](../docs/architecture/multi-session.md#6-schematy-i-wspólne-zasady-api-docelowego).

## Losowanie parametrów RSA i DH (#96)

Backend udostępnia dwie trasy bez body żądania:

- `POST /api/v1/rsa/demo/parameters` zwraca `{"p":...,"q":...,"e":...}`;
- `POST /api/v1/dh/demo/parameters` zwraca `{"prime":...,"generator":...}`.

Parametry są losowane przez `secrets` w zakresie 16-bitowych liczb pierwszych
`257..65521`. RSA jest zatwierdzane przez istniejący keygen CryptoCore. DH wymaga
addytywnego symbolu opisanego w
[CRYPTOCORE_PARAMETER_VALIDATION.md](CRYPTOCORE_PARAMETER_VALIDATION.md). Brak
symbolu daje kontrolowane `503` wyłącznie na trasie losowania DH.

Każde żądanie ma wspólny limit 256 losowań, ograniczoną kolejkę obliczeń i
osobny limit 10 żądań na minutę z burstem 2. Wyczerpanie prób zwraca
`503 PARAMETER_GENERATION_EXHAUSTED`; nasycenie kolejki `503 CRYPTO_BUSY`, a
nadmiar żądań `429 RATE_LIMITED`. Ograniczenia obowiązują również w trybie
legacy i są niezależne od limitu tekstowego RSA. Odpowiedź RSA nie zawiera `d` ani
`phi`, a bezpieczny format logów Nginx nie zapisuje treści odpowiedzi.


## Generowanie kluczy RSA (#56)

`POST /api/v1/rsa/demo/keygen` przyjmuje dokładnie trzy wymagane pola
`p`, `q` i `e`. Wszystkie muszą być liczbami całkowitymi JSON w zakresie
`0..4294967295`. Błędy schematu zwracają HTTP 422 z kodem `INVALID_REQUEST`.

```sh
curl --fail-with-body http://127.0.0.1:8000/api/v1/rsa/demo/keygen \
  -H 'Content-Type: application/json' \
  -d '{"p":61,"q":53,"e":17}'
```

Odpowiedź HTTP 200:

```json
{"n":3233,"e":17,"d":2753,"phi":3120}
```

Wynik zawiera moduł `n = p*q`, wykładnik publiczny `e`, prywatny wykładnik
`d` i wartość `phi = (p - 1)*(q - 1)`. Do istniejącego endpointu szyfrowania
przekaż `n` jako `modulus` i `e` jako `public_exponent`. Dla wiadomości
`65` szyfrogram wyniesie `2790`. Prywatny wykładnik jest ujawniany na potrzeby
demonstracji edukacyjnej. Przykład i schematy są dostępne w Swagger UI (`/docs`).

### ABI CryptoCore (#55)

Adapter oczekuje funkcji
`radh_status_t radh_rsa_keygen_u32(uint32_t p, uint32_t q, uint32_t e, radh_rsa_keygen_result_t *result)`.
Typ `radh_rsa_keygen_result_t` ma pola `n`, `e`, `d`, `phi` w tej kolejności,
każde typu `uint32_t`. Status ma rozmiar `int`. C zapisuje pełny wynik przy
`OK = 0` i pozostawia bufor bez zmian przy błędzie. Po sprawdzeniu wskaźnika
C sprawdza warunki w poniższej kolejności. Każdy z tych błędów zwraca HTTP 422
w formacie `ErrorResponse`.

| Status C | Wartość | `error.code` | Warunek |
| --- | --- | --- | --- |
| `RADH_STATUS_RSA_KEYGEN_INVALID_P` | 8 | `INVALID_P` | `p` nie jest pierwsza |
| `RADH_STATUS_RSA_KEYGEN_INVALID_Q` | 9 | `INVALID_Q` | `q` nie jest pierwsza |
| `RADH_STATUS_RSA_KEYGEN_EQUAL_PRIMES` | 10 | `EQUAL_PRIMES` | `p == q` |
| `RADH_STATUS_RSA_KEYGEN_MODULUS_OVERFLOW` | 11 | `MODULUS_OVERFLOW` | `p*q > UINT32_MAX` |
| `RADH_STATUS_RSA_KEYGEN_INVALID_EXPONENT` | 12 | `INVALID_KEYGEN_EXPONENT` | `e <= 1` lub `e >= phi` |
| `RADH_STATUS_RSA_KEYGEN_EXPONENT_NOT_COPRIME` | 13 | `EXPONENT_NOT_COPRIME` | `NWD(e, phi) != 1` |

Nieoczekiwany status C, w tym `INVALID_POINTER`, zwraca 500
(`INTERNAL_ERROR`). Dopóki zainstalowana biblioteka C nie eksportuje funkcji
z #55, wywołanie keygen zwraca 503 (`CRYPTO_CORE_UNAVAILABLE`).
Po wdrożeniu #55 przebuduj bibliotekę i zrestartuj backend.

## Wymiana kluczy DH — kontrakt API (#13, #29)

`POST /api/v1/dh/demo/exchange` przyjmuje dokładnie cztery wymagane pola:
`prime`, `generator`, `alice_secret`, `bob_secret`. Każde musi być liczbą
całkowitą JSON w zakresie `0..4294967295`; ciągi, liczby zmiennoprzecinkowe,
wartości logiczne, `null` i dodatkowe pola są odrzucane (422, `INVALID_REQUEST`).

CryptoCore sprawdza kolejno: pierwszość `prime`, `2 <= generator < prime`,
dodatniość obu sekretów. Sekrety mogą być >= `prime`, aż do `4294967295`.
Pierwotność generatora nie jest sprawdzana, wynik równy 1 jest dozwolony.
`prime=2` nie ma dopuszczalnego generatora. Błędy matematyczne zwracają HTTP 422
z kodem `INVALID_PRIME`, `INVALID_GENERATOR` albo `INVALID_SECRET`.
Nieznany status C lub niepoprawny wskaźnik oznacza 500 (`INTERNAL_ERROR`),
a brak, uszkodzenie lub stara biblioteka bez symbolu DH: 503
(`CRYPTO_CORE_UNAVAILABLE`). Po aktualizacji przebuduj C i zrestartuj backend.

```sh
curl --fail-with-body http://127.0.0.1:8000/api/v1/dh/demo/exchange \
  -H 'Content-Type: application/json' \
  -d '{"prime":23,"generator":5,"alice_secret":6,"bob_secret":15}'
```

Odpowiedź HTTP 200 (nazwy pól zgodne z kontraktem w #13):

```json
{"alice_public":8,"bob_public":19,"alice_shared_key":2,"bob_shared_key":2}
```

`alice_public = g^a mod p`, `bob_public = g^b mod p`,
`alice_shared_key = B^a mod p`, `bob_shared_key = A^b mod p`.
Wszystkie cztery wyniki są obliczane przez C, nie przez Python.
Jest to demonstracja 32-bitowa, bez uwierzytelniania i ochrony przed MITM;
nie służy do zabezpieczania rzeczywistych danych.

W Swagger UI (`/docs`) rozwiń **DH**, wybierz **Try it out** i **Execute**.
Przykład jest wypełniony powyższymi parametrami. Schematy wejścia, wyjścia oraz
błędów są dostępne także pod `/openapi.json`. Endpoint RSA pozostaje dostępny.


## Wspólny format błędów HTTP (#26)

Błędy kontrolowane przez aplikację FastAPI (RSA, DH, walidacja i wyjątki HTTP
routera/frameworka) zwracają `ErrorResponse`:

```json
{"error":{"code":"NOT_FOUND","message":"Nie znaleziono zasobu."}}
```

| HTTP | Kod | Komunikat |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | Nie można odczytać żądania. |
| 404 | `NOT_FOUND` | Nie znaleziono zasobu. |
| 405 | `METHOD_NOT_ALLOWED` | Metoda HTTP jest niedozwolona dla tego zasobu. |
| 422 | `INVALID_REQUEST` lub kod CryptoCore | Błąd walidacji danych |
| 500 | `INTERNAL_ERROR` | Nieoczekiwany status CryptoCore |
| 503 | `CRYPTO_CORE_UNAVAILABLE` | Biblioteka CryptoCore jest niedostępna. |

Pozostałe wyjątki HTTP zachowują status i używają kodu `HTTP_<status>` oraz
komunikatu „Nie można obsłużyć żądania.”. Nagłówki wyjątku pozostają zachowane,
w szczególności `Allow: POST` dla 405. Szczegóły wewnętrzne nie trafiają do JSON.
Ten kontrakt dotyczy odpowiedzi aplikacji, nie błędów protokołu odrzuconych
przez uvicorn przed wejściem do FastAPI ani błędów zewnętrznego proxy.

### Reprodukcja i akceptacja poprawki #26

Uruchom API według instrukcji powyżej. Przed poprawką poniższe żądania zwracały
`{"detail":"Not Found"}` (404), `{"detail":"Method Not Allowed"}` (405)
oraz `{"detail":"There was an error parsing the body"}` (400).
Po poprawce każde zwraca `{"error":{"code":"...","message":"..."}}`
z kodem i komunikatem z tabeli, bez zmiany statusu HTTP.

```sh
# 404
curl -i http://127.0.0.1:8000/nie-istnieje
# 405, dodatkowo musi zachować Allow: POST
curl -i http://127.0.0.1:8000/api/v1/rsa/demo/encrypt
# 400: liczba przekraczająca domyślny limit konwersji cyfr w Pythonie
python3 -c 'print("{\"message\":" + "9" * 5000 + ",\"public_exponent\":17,\"modulus\":3233}")' | \
  curl -i http://127.0.0.1:8000/api/v1/rsa/demo/encrypt \
    -H 'Content-Type: application/json' --data-binary @-
```

Kryteria automatycznie sprawdza `test_framework_errors_use_common_error_format`
w `tests/test_api_robustness.py` (testy z PR #27, usunięte `xfail`).
Testy jednostkowe w `tests/test_backend_unit.py` sprawdzają adapter DH/RSA,
modele DH, mapowanie statusów i zachowanie nagłówków HTTP bez serwera i biblioteki C.
Testy integracyjne DH są zakresem osobnego zadania QA #30.

## Sesje DH (#37)

Kontrakt koordynatora, kolejki HTTP, klient transportu dla węzłów #36 oraz
instrukcja uruchomienia: [DH_SESSIONS.md](DH_SESSIONS.md).
Serwer sesji uruchamiaj z jednym workerem; jego stan jest ulotny.

Routing MITM i uruchomienie Mallory (#41): [MITM_SESSIONS.md](MITM_SESSIONS.md).
