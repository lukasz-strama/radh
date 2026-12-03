"""Smoke Compose v2 na loopback lub w lokalnym stagingu z własnym CA."""
import argparse
import http.client
import ipaddress
import json
import re
import secrets
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

STAGING_NETWORKS = tuple(ipaddress.IPv4Network(cidr) for cidr in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
))
SESSIONS = '/api/v2/dh/sessions'
DH_ROLES = {'alice', 'bob'}


class SmokeError(Exception):
    """Wyłącznie bezpieczna etykieta kroku, bez treści odpowiedzi i poświadczeń."""


def check(condition: bool, label: str) -> None:
    if not condition:
        raise SmokeError(label)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class StagingConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, *, staging_ip: str, context: ssl.SSLContext, **kwargs):
        super().__init__(host, context=context, **kwargs)
        self.staging_ip = staging_ip
        self.tls_context = context

    def connect(self) -> None:
        # Adres jest jawnie przypięty. SNI i walidacja certyfikatu nadal używają radh.test.
        sock = socket.create_connection((self.staging_ip, self.port), self.timeout)
        try:
            self.sock = self.tls_context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class StagingHTTPSHandler(HTTPSHandler):
    def __init__(self, staging_ip: str, context: ssl.SSLContext):
        super().__init__(context=context)
        self.staging_ip = staging_ip
        self.tls_context = context

    def https_open(self, request):
        def connect(host, **kwargs):
            return StagingConnection(host, staging_ip=self.staging_ip,
                                     context=self.tls_context, **kwargs)
        return self.do_open(connect, request)


class Client:
    def __init__(self, url: str, ca_file: Path | None = None, staging_ip: str | None = None):
        parsed = urlsplit(url)
        if (parsed.username or parsed.password or parsed.path not in ('', '/')
                or parsed.query or parsed.fragment):
            raise SmokeError('Wymagany lokalny URL bez ścieżki i poświadczeń.')
        self.staging_ip = None
        self.tls_context = None
        if parsed.scheme == 'https' and parsed.netloc == 'radh.test':
            check(ca_file is not None and staging_ip is not None, 'Wymagane --ca-file i --staging-ip.')
            try:
                address = ipaddress.IPv4Address(staging_ip)
                check(any(address in network for network in STAGING_NETWORKS),
                      'IPv4 stagingu musi należeć do prywatnej sieci RFC1918.')
                self.tls_context = ssl.create_default_context(cafile=str(ca_file))
            except ValueError:
                raise SmokeError('Niepoprawny IPv4 stagingu.') from None
            except OSError:
                raise SmokeError('Nie można odczytać zaufanego CA.') from None
            self.staging_ip = str(address)
        elif (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
              or ca_file is not None or staging_ip is not None):
            raise SmokeError('Użyj HTTP loopback lub https://radh.test z lokalnym CA.')
        self.base = url.rstrip('/')

    def request(self, method: str, path: str, *, body=None, token=None, key=None,
                epoch=None, expected=(200,), retry=True):
        headers = {'Content-Type': 'application/json', 'Origin': self.base}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if key:
            headers['Idempotency-Key'] = key
        if epoch:
            headers['X-Backend-Epoch'] = epoch
        payload = None if body is None else json.dumps(body).encode()
        deadline = time.monotonic() + 45
        # Osobny opener na wywołanie: także przy równoległych startach.
        handlers = [ProxyHandler({}), NoRedirect()]
        if self.tls_context is not None:
            handlers.append(StagingHTTPSHandler(self.staging_ip, self.tls_context))
        opener = build_opener(*handlers)
        while True:
            request = Request(self.base + path, data=payload, headers=headers, method=method)
            try:
                response = opener.open(request, timeout=5)
            except HTTPError as error:
                response = error
            except (URLError, OSError, TimeoutError) as error:
                if isinstance(error, ssl.SSLCertVerificationError) or isinstance(
                        getattr(error, 'reason', None), ssl.SSLCertVerificationError):
                    raise SmokeError('Certyfikat lub hostname stagingu nie przeszedł weryfikacji.') from None
                if isinstance(error, PermissionError) or isinstance(getattr(error, 'reason', None), PermissionError):
                    raise SmokeError('Środowisko blokuje otwieranie socketów.') from None
                # Stałe klucze/id sesji zachowują idempotencję także przy utracie odpowiedzi.
                if not retry or time.monotonic() >= deadline:
                    raise SmokeError('Brak połączenia z lokalnymi usługami.') from None
                time.sleep(1)
                continue
            with response:
                status = response.code
                raw = response.read(131073)
                check(len(raw) <= 131072, 'Za duża odpowiedź.')
                response_headers = response.headers
            if retry and status in (429, 503) and time.monotonic() < deadline:
                value = response_headers.get('Retry-After', '1')
                time.sleep(min(30, max(1, int(value))) if value.isdigit() else 1)
                continue
            check(status in expected, f'{method}: nieoczekiwany status HTTP {status}.')
            check('no-store' in response_headers.get('Cache-Control', ''), 'Brak no-store.')
            if not raw or method == 'HEAD':
                return status, None, response_headers
            try:
                data = json.loads(raw)
            except (ValueError, UnicodeError):
                # TRACE i błędy wbudowane Nginx mogą zwracać HTML.
                check(status >= 400, 'Niepoprawny JSON sukcesu.')
                data = None
            return status, data, response_headers


def main() -> None:
    parser = argparse.ArgumentParser(description='Lokalny smoke Compose DH v2 i RSA.')
    parser.add_argument('--url', default='http://127.0.0.1:8080')
    parser.add_argument('--ca-file', type=Path, help='Zaufany publiczny certyfikat lokalnego CA.')
    parser.add_argument('--staging-ip', help='Prywatny IPv4 VM stagingowej.')
    parser.add_argument('--diagnostics', action='store_true')
    args = parser.parse_args()
    run_smoke(Client(args.url, args.ca_file, args.staging_ip), args.diagnostics)


def create_session(client, epoch, mode, scenario='classic', prime=23, generator=5):
    _, result, _ = client.request('POST', SESSIONS, key=secrets.token_urlsafe(32),
                                  epoch=epoch, expected=(201,), body={
                                      'prime': prime, 'generator': generator, 'mode': mode,
                                      'scenario': scenario, 'diagnostics_enabled': True,
                                  })
    sid, token = result['session']['session_id'], result['session_token']
    check(bool(re.fullmatch('[0-9a-f]{32}', sid)) and bool(re.fullmatch('[A-Za-z0-9_-]{43}', token)),
          'Format poświadczenia sesji.')
    return SESSIONS + '/' + sid, token


def verify_rsa(client):
    path = '/api/v1/rsa/demo/'
    _, key, _ = client.request('POST', path+'keygen', body={'p':61,'q':53,'e':17})
    check(key == {'n':3233,'e':17,'d':2753,'phi':3120}, 'RSA keygen.')
    public = {'public_exponent':17,'modulus':3233}
    private = {'private_exponent':2753,'modulus':3233}
    _, cipher, _ = client.request('POST', path+'encrypt', body=dict(public, message=65))
    check(cipher == {'ciphertext':2790}, 'RSA encrypt.')
    _, numeric, _ = client.request('POST', path+'decrypt', body=dict(private, ciphertext=2790))
    check(numeric == {'message':65}, 'RSA decrypt.')
    for plaintext in ('RADH smoke', 'Zażółć gęślą jaźń'):
        _, encrypted, _ = client.request('POST', path+'text/encrypt', body=dict(public, text=plaintext))
        ciphertexts = encrypted['ciphertexts']
        check(ciphertexts == [pow(byte, 17, 3233) for byte in plaintext.encode('utf-8')],
              'RSA szyfrowanie bajtów UTF-8.')
        _, recovered, _ = client.request('POST', path+'text/decrypt',
                                         body=dict(private, ciphertexts=ciphertexts))
        check(recovered == {'text': plaintext}, 'RSA odszyfrowanie tekstu UTF-8.')
    print('RSA liczbowy, ASCII i UTF-8: OK')


def transcript_hash(view, signer, public, keys):
    # Niezależny wzorzec testowy według backend/AUTHENTICATED_DH.md.
    fields = {
        'session_id': view['session_id'], 'backend_epoch': view['backend_epoch'],
        'signer': signer, 'prime': view['prime'], 'generator': view['generator'],
        'alice_public': public['alice'], 'bob_public': public['bob'],
        'alice_rsa_n': keys['alice']['modulus'], 'alice_rsa_e': keys['alice']['public_exponent'],
        'bob_rsa_n': keys['bob']['modulus'], 'bob_rsa_e': keys['bob']['public_exponent'],
    }
    transcript = '\n'.join(['RADH-SIGNED-DH-V1', *(f'{name}={value}' for name, value in fields.items())])
    return sha256(transcript.encode('ascii')).hexdigest()


def check_authenticated(view, changed):
    auth = view['authentication']
    keys = {key['owner']: key for key in auth['trusted_keys']}
    signatures = {sig['signer']: sig for sig in auth['signatures']}
    reports = auth['verifications']
    check(len(auth['trusted_keys']) == len(auth['signatures']) == 2
          and keys.keys() == signatures.keys() == DH_ROLES, 'RSA + DH: klucze i podpisy obu stron.')
    check(all(record['session_id'] == view['session_id'] and record['backend_epoch'] == view['backend_epoch']
              for group in (keys.values(), signatures.values(), reports) for record in group),
          'RSA + DH: izolacja danych uwierzytelnienia.')
    sent = {message['sender']: message['public_value'] for message in view['messages']}
    original = {item['original_sender']: item['original_value'] for item in view['interceptions']} or sent
    expected_hashes = {}
    for signer, signature in signatures.items():
        public = dict(sent)
        public[signer] = original[signer]
        digest = transcript_hash(view, signer, public, keys)
        n, e = keys[signer]['modulus'], keys[signer]['public_exponent']
        check(255 < n <= 2**32-1 and 1 < e < n and 0 <= signature['signature'] < n
              and signature['transcript_hash'] == digest
              and pow(signature['signature'], e, n) == int(digest, 16) % n,
              'RSA + DH: niezależna weryfikacja transkryptu i podpisu.')
        expected_hashes[signer] = digest
    verifiers = {report['verifier'] for report in reports}
    check(bool(reports) and len(reports) == len(verifiers) <= 2 and verifiers <= DH_ROLES,
          'RSA + DH: role weryfikatorów.')
    for report in reports:
        signer, verifier = report['signer'], report['verifier']
        receiver_view = dict(sent)
        receiver_view[verifier] = original[verifier]
        digest = transcript_hash(view, signer, receiver_view, keys)
        check(signer in DH_ROLES - {verifier} and report['transcript_hash'] == digest
              and report['published_transcript_hash'] == expected_hashes[signer]
              and report['verified'] is (not changed)
              and (digest != expected_hashes[signer]) == changed, 'RSA + DH: wynik weryfikacji.')
    if changed:
        check(view['status'] == 'failed' and view['failure_code'] == 'SIGNATURE_VERIFICATION_FAILED'
              and all(message['status'] != 'processed' for message in view['messages']),
              'RSA + DH MITM: podmieniony transkrypt został zaakceptowany lub ma zły stan.')
    else:
        check(view['status'] == 'completed' and verifiers == DH_ROLES
              and view['participants'] == {'alice':'verified','bob':'verified'}
              and len(view['messages']) == 2 and all(msg['status']=='processed' for msg in view['messages']),
              'RSA + DH: brak dwóch weryfikacji, ACK lub ukończenia.')


def signed_exchange(client, epoch, mode, diagnostics):
    # Pełna grupa zmniejsza szansę przypadkowego braku podmiany.
    path, token = create_session(client, epoch, mode, 'authenticated', 65537, 3)
    try:
        client.request('POST', path+'/start', token=token)
        deadline = time.monotonic() + 40
        while True:
            _, state, _ = client.request('GET', path, token=token)
            check(state['backend_epoch'] == epoch and state['session_id'] == path.rsplit('/',1)[1]
                  and state['scenario'] == 'authenticated' and state['mode'] == mode,
                  'RSA + DH: tożsamość sesji.')
            if state['status'] in ('completed', 'failed'):
                break
            check(state['status'] == 'running' and time.monotonic() < deadline, 'Timeout RSA + DH.')
            time.sleep(2)
        interceptions = state['interceptions']
        check(len(interceptions) == (2 if mode == 'mitm' else 0)
              and all(item['delivered_value'] is not None for item in interceptions),
              'RSA + DH: brak doręczenia w przechwyceniu.')
        changed = any(item['original_value'] != item['delivered_value'] for item in interceptions)
        check_authenticated(state, changed)
        deadline = time.monotonic() + 25
        while True:
            _, alice_bob, _ = client.request('GET', path+'/diagnostics', token=token)
            _, mallory, _ = client.request('GET', path+'/diagnostics/mallory', token=token)
            if changed or not diagnostics:
                check(all(value is None for value in [*alice_bob.values(), *mallory.values()]),
                      'RSA + DH: ujawniono K w sesji odrzuconej albo bez opt-in.')
                break
            if all(value is not None for value in alice_bob.values()):
                check(alice_bob['alice'] == alice_bob['bob'], 'RSA + DH: niezgodne K.')
                break
            check(time.monotonic() < deadline, 'RSA + DH: brak diagnostyki z opt-in.')
            time.sleep(2)
        return changed
    finally:
        client.request('DELETE', path, token=token, expected=(204,404,410))


def verify_signed(client, epoch, diagnostics):
    signed_exchange(client, epoch, 'normal', diagnostics)
    print('RSA + DH normal, podpisy i ACK obu stron: OK')
    for attempt in range(1, 4):
        if signed_exchange(client, epoch, 'mitm', diagnostics):
            print(f'RSA + DH MITM, faktyczna podmiana odrzucona bez K (próba {attempt}): OK')
            return
        print(f'RSA + DH MITM, próba {attempt}/3 bez zmiany wartości publicznych.')
    raise SmokeError('RSA + DH MITM: brak rzeczywistej podmiany po trzech próbach.')


def run_smoke(client, diagnostics=False):
    root = SESSIONS
    probe = root + '/' + 'a' * 32
    for method, path, status in [
        ('GET','/internal',403), ('GET','/internal/health/ready',403),
        ('GET','/api/v1/dh/sessions/current',404), ('POST','/api/v1/dh/sessions',404),
        ('POST','/api/v1/dh/nodes/alice/heartbeat',404),
        ('POST',probe+'/messages',404), ('POST',probe+'/messages/bob-public/ack',404),
        ('POST',probe+'/interceptions/alice-public/forward',404),
        ('POST',probe+'/diagnostics',403), ('POST',probe+'/diagnostics/mallory',403),
        ('PUT',probe,403), ('HEAD','/api/v2/dh/nodes',403),
        ('GET',root+'/BAD',404), ('GET','/openapi.json',403),
        ('GET','/docs',403), ('GET','/redoc',403),
    ]:
        client.request(method, path, expected=(status,))
    print('Allowlista proxy: OK')
    verify_rsa(client)
    deadline = time.monotonic()+40
    while True:
        _, presence, headers = client.request('GET','/api/v2/dh/nodes')
        epoch = headers.get('X-Backend-Epoch','')
        check(bool(re.fullmatch('[0-9a-f]{32}',epoch)), 'Epoch obecności.')
        if all(presence[role]['online'] is True for role in ('alice','bob','mallory')):
            break
        check(time.monotonic() < deadline, 'Brak rejestracji węzłów.')
        time.sleep(2)
    created = []
    try:
        creation_keys = [secrets.token_urlsafe(32),secrets.token_urlsafe(32)]
        for mode, creation_key in zip(('normal','mitm'), creation_keys):
            body = dict(prime=23,generator=5,mode=mode,diagnostics_enabled=True)
            # Opt-in właściciela jest celowo true także przy lokalnym RADH_DIAGNOSTICS=0.
            _, result, _ = client.request('POST',root,body=body,key=creation_key,epoch=epoch,expected=(201,))
            sid, token = result['session']['session_id'], result['session_token']
            check(bool(re.fullmatch('[0-9a-f]{32}',sid)) and bool(re.fullmatch('[A-Za-z0-9_-]{43}',token)), 'Format poświadczenia.')
            created.append((sid,token))
            if mode == 'normal':
                _, repeated, _ = client.request('POST',root,body=body,key=creation_key,epoch=epoch,expected=(201,))
                check(repeated == result, 'Idempotencja create.')
        check(created[0][0] != created[1][0] and created[0][1] != created[1][1]
              and creation_keys[0] != creation_keys[1], 'Izolacja poświadczeń.')
        path = root+'/'+created[0][0]
        _, before, _ = client.request('GET',path,token=created[0][1])
        client.request('POST',path+'/start',expected=(401,))
        client.request('POST',path+'/cancel',token=created[1][1],expected=(404,))
        _, after, _ = client.request('GET',path,token=created[0][1])
        check(before == after, 'Nieautoryzowana mutacja stanu.')
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(client.request,'POST',root+'/'+sid+'/start',token=token)
                       for sid,token in created]
            for future in futures:
                future.result()
        deadline = time.monotonic()+40
        overlap = False
        while True:
            states = [client.request('GET',root+'/'+sid,token=token)[1] for sid,token in created]
            overlap |= all(s['status'] == 'running' for s in states)
            check(all(s['status'] in ('running','completed') for s in states), 'Nieudany protokół DH.')
            if all(s['status'] == 'completed' for s in states):
                break
            check(time.monotonic() < deadline, 'Timeout DH.')
            time.sleep(2)
        print('Normal i MITM zakończone; równoległe starty: OK')
        print('Zaobserwowano oba running.' if overlap else
              'Nie zaobserwowano obu running: nakładanie stanów nie zostało udowodnione.')
        for index, (sid, token) in enumerate(created):
            path = root+'/'+sid
            state = states[index]
            check(state['session_id'] == sid and state['backend_epoch'] == epoch, 'Tożsamość sesji.')
            check(state['participants'] == {'alice':'received','bob':'received'}, 'ACK obu uczestników.')
            check(len(state['messages']) == 2 and all(m['status']=='processed' for m in state['messages']), 'Wiadomości.')
            check({m['message_id'] for m in state['messages']} == {'alice-public','bob-public'}, 'ID wiadomości.')
            check(len(state['interceptions']) == index*2, 'Izolacja przechwyceń.')
            check(all(type(m['public_value']) is int and 1 <= m['public_value'] < 23
                      for m in state['messages']), 'Zakres wartości publicznych.')
            check(all(i['status']=='processed' and 1 <= i['original_value'] < 23
                      and 1 <= i['delivered_value'] < 23 for i in state['interceptions']), 'Przechwycenia MITM.')
            _, history, _ = client.request('GET',path+'/events?after=0&limit=32',token=token)
            check(history['session_id'] == sid and history['backend_epoch'] == epoch, 'Izolacja historii.')
            events = history['events']
            check([e['sequence'] for e in events] == list(range(1,len(events)+1)), 'Sekwencja zdarzeń.')
            check(events[0]['type']=='session_created' and events[-1]['type']=='session_completed', 'Historia protokołu.')
            deadline = time.monotonic()+25
            while True:
                _, diag, _ = client.request('GET',path+'/diagnostics',token=token)
                _, mallory, _ = client.request('GET',path+'/diagnostics/mallory',token=token)
                values = list(diag.values()) + (list(mallory.values()) if index else [])
                if not diagnostics or all(v is not None for v in values):
                    break
                check(time.monotonic()<deadline,'Brak diagnostyki w oknie raportowania.')
                time.sleep(2)
            if diagnostics:
                check(all(type(v) is int and 1 <= v < 23 for v in values), 'Zakres diagnostyki.')
                if not index:
                    check(all(v is None for v in mallory.values()), 'Mallory w sesji normal.')
                if index:
                    check(diag['alice']==mallory['shared_with_alice'] and diag['bob']==mallory['shared_with_bob'], 'Zgodność MITM.')
                else:
                    check(diag['alice']==diag['bob'], 'Zgodność normal.')
            else:
                check(all(v is None for v in [*diag.values(),*mallory.values()]), 'Ujawniona diagnostyka bez opt-in węzłów.')
            check(not any(k in state for k in ('shared_secret','alice_secret','bob_secret','x','y')), 'Sekret w SessionView.')
        # Usunięcie jednego rekordu nie zmienia ukończonego protokołu drugiego.
        survivor_path = root+'/'+created[1][0]
        _, before, _ = client.request('GET',survivor_path,token=created[1][1])
        for _ in range(2):
            client.request('DELETE',root+'/'+created[0][0],token=created[0][1],expected=(204,))
        client.request('GET',root+'/'+created[0][0],token=created[0][1],expected=(410,))
        _, after, _ = client.request('GET',survivor_path,token=created[1][1])
        check(before==after,'DELETE zmieniło inną sesję.')
        print('Autoryzacja, idempotencja, izolacja i diagnostyka: OK')
    finally:
        cleanup_failed = False
        for sid,token in created:
            try:
                client.request('DELETE',root+'/'+sid,token=token,expected=(204,404,410))
            except Exception:
                cleanup_failed = True
        if cleanup_failed:
            raise SmokeError('Nie udało się posprzątać wszystkich własnych sesji; zadziała TTL.')
    print('Cleanup własnych sesji: OK')
    verify_signed(client, epoch, diagnostics)


if __name__ == '__main__':
    try:
        main()
    except SmokeError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit('Smoke przerwany: sprawdź dostępność lokalnego proxy i usług (bez wypisywania odpowiedzi).') from None
