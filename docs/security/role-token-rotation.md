# Rotacja i odwołanie tokenów ról — G13

Procedura dla #123. Dotyczy wyłącznie tokenów usług Alice, Bob i Mallory;
nie zmienia tokenów właścicieli sesji ani kluczy TLS. Operacje wykonuje operator
na autoryzowanym lokalnym lub prywatnym stagingu, bez publicznego ingressu.

## Kontrakt

- Każda rola ma niezależny, losowy token 256-bitowy w pliku
  `.local/secrets/<rola>` oraz chroniony slot `.previous` używany tylko podczas
  rotacji. Katalog ma `root:root/0700`, pliki `10001:10001/0400`.
- Backend montuje trzy bieżące pliki i trzy sloty poprzednich tokenów. Każdy
  węzeł montuje wyłącznie bieżący plik swojej roli. Web nie ma dostępu.
- `SIGHUP` przeładowuje kompletny snapshot backendu atomowo. Błąd formatu,
  duplikat między rolami lub grace ponad 60 s zachowuje poprzedni snapshot.
- Węzeł przeładowuje tylko swój token, zachowując proces, `instance_id`,
  epoch i aktywnych agentów. Pozostałe role nie są zatrzymywane.
- Poprzedni token jest akceptowany do zapisanego deadline, nigdy dłużej niż
  `ROLE_TOKEN_GRACE_SECONDS` (domyślnie i maksymalnie 60 s). Po deadline backend
  odrzuca go automatycznie; `revoke` odwołuje go natychmiast i czyści slot.

Tokeny nie trafiają do argumentów procesów, zmiennych środowiskowych, obrazu,
Git, logów ani stdout. Skrypt wypisuje tylko rolę i deadline.

## Przygotowanie lub migracja istniejącego wdrożenia

Po pobraniu wersji zawierającej #123 wykonaj inicjalizator. Nie zmienia on
istniejących bieżących tokenów; dodaje puste, chronione sloty `.previous`.

```sh
sudo python3 deploy/init_secrets.py
sudo docker compose config --quiet
sudo docker compose up -d --build --wait
```

Sprawdź sześć plików bez wyświetlania zawartości:

```sh
sudo find .local/secrets -maxdepth 1 -type f ! -name '.rotation.lock' \
  -printf '%f owner=%U:%G mode=%m bytes=%s\n'
```

## Rotacja jednej roli

Przykład Alice z pełnym oknem 60 s:

```sh
sudo python3 deploy/rotate_role_token.py rotate alice --grace-seconds 60
sudo python3 deploy/rotate_role_token.py status alice
sudo docker compose ps
```

Skrypt pod blokadą generuje nowy token, zapisuje stary z deadline w
`alice.previous`, podmienia `alice`, a następnie wysyła `SIGHUP` do backendu.
Przed przełączeniem Alice potwierdza nowy token przez prywatny listener
backendu; sekret przekazuje procesowi wyłącznie przez stdin. Jeżeli backend nie
potwierdzi nowego tokenu, Alice pozostaje na działającym starym poświadczeniu.
Skrypt nie wykonuje `restart`, `up`, `down` ani nie zmienia `instance_id`.

Blokada `.rotation.lock` obejmuje zapis, sygnały i weryfikację backendu.
Druga instancja narzędzia kończy pracę po wykryciu blokady. Nie edytuj
plików ręcznie podczas operacji. Skrypt sprawdza metadane otwartego pliku
przed zapisem i zachowuje jego inode, żeby działające bind mounty odczytywały
nową treść. Zapis w miejscu nie jest atomowy. Przerwanie zapisu lub błąd I/O
może pozostawić niekompletną treść. W takiej sytuacji sprawdź stan slotów
przez `status`, przywróć poprawny stan poświadczeń z zaufanego źródła i
dopiero wtedy przeładuj usługi. Zachowaj istniejące inode i tryb 0400.

Jeżeli Docker/Compose przerwie etap sygnałów, pliki pozostają w bezpiecznym
stanie. Po usunięciu przyczyny ponów samo przeładowanie:

```sh
sudo python3 deploy/rotate_role_token.py reload alice
```

Gdy nowy token działa, zakończ okres przejściowy wcześniej:

```sh
sudo python3 deploy/rotate_role_token.py revoke alice
sudo python3 deploy/rotate_role_token.py status alice
```

Bez `revoke` stary token i tak przestaje działać po deadline. Polecenie
`revoke` dodatkowo usuwa go z pliku i atomowo przeładowuje backend. Rotacje ról
wykonuj kolejno: Alice, Bob, Mallory. Skrypt odmawia nałożenia drugiej rotacji
tej samej roli.

Na stagingu każde polecenie otrzymuje oba pliki Compose, przykładowo:

```sh
sudo python3 deploy/rotate_role_token.py rotate bob --grace-seconds 60 \
  -f compose.yaml -f compose.staging.yaml
sudo python3 deploy/rotate_role_token.py revoke bob \
  -f compose.yaml -f compose.staging.yaml
```

## Odwołanie awaryjne

Przy podejrzeniu wycieku nie czekaj na grace. Jeżeli rotacja nie jest aktywna,
najpierw uruchom `rotate <rola> --grace-seconds 1`, potwierdź przeładowanie,
a następnie `revoke <rola>`. Zabezpiecz wyłącznie zredagowane logi i metadane;
nie kopiuj tokenu do issue, czatu ani raportu. Jeżeli przejęto host lub backend,
rotacja pliku nie wystarcza: odizoluj host i odtwórz cały zestaw z zaufanych
obrazów zgodnie z procedurą incydentu w `release-gate.md`.

## Odbiór operatora i QA

Testy jednostkowe odtwarzają możliwość otwarcia pliku 0400 do zapisu przez
operatora root. Walidują rzeczywiste metadane deskryptora i treść plików
testowych. Próbę zapisu i rotacji na plikach 10001:10001/0400 z działającymi
bind mountami wykonaj na stagingu jako operator.

Dla każdej roli zapisz: SHA, czas startu/deadline, PID backendu i węzła przed
i po, wynik nowego tokenu, wynik starego tokenu w grace i po deadline oraz wynik
normal/MITM/authenticated. Nie zapisuj wartości tokenów. Potwierdź również:

- brak restartu backendu i pozostałych ról;
- niezmieniony `instance_id`, działanie fencing i brak cross-session writes;
- brak tokenów w `git grep`, build context, obrazie, inspect/env i logach;
- odrzucenie obcego Origin oraz nagłówki CSP, no-referrer, nosniff i no-store
  na 2xx, 4xx i kontrolowanym 5xx.

Indeks testów i formularz dowodu: [issue-123-security-evidence.md](../qa/issue-123-security-evidence.md).
