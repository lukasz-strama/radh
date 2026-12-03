"""Lokalny urząd CA i certyfikat serwera stagingowego na Linux."""

import argparse
import os
import secrets
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

HOSTNAME = "radh.test"
WEB_GID = 101
SERVER_DAYS = 90
WARNING_SECONDS = 14 * 24 * 60 * 60
TLS_DIRECTORY = Path(__file__).resolve().parents[1] / ".local" / "tls"
SELINUX_ENFORCE = Path("/sys/fs/selinux/enforce")


class TlsError(Exception):
    """Komunikat bez zawartości certyfikatów i kluczy."""


def openssl(*arguments: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["openssl", *arguments], check=check, capture_output=True, text=True,
    )


def serial() -> str:
    return "0x" + secrets.token_hex(16)


def require_mode(path: Path, file_type: int, mode: int, gid: int | None = None) -> None:
    info = path.lstat()
    if (stat.S_IFMT(info.st_mode) != file_type or stat.S_IMODE(info.st_mode) != mode
            or info.st_uid != os.geteuid() or (gid is not None and info.st_gid != gid)
            or (file_type == stat.S_IFREG and info.st_nlink != 1)):
        raise TlsError(f"Niepoprawny typ, właściciel lub uprawnienia {path.name}.")


def label_for_web(path: Path) -> None:
    if SELINUX_ENFORCE.is_file():
        # Compose może pominąć relabel przy create_host_path=false.
        subprocess.run(["chcon", "--type=container_file_t", "--range=s0", "--", str(path)],
                       check=True, capture_output=True)


def publish(path: Path, data: bytes, mode: int, web_gid: int | None = None) -> None:
    # Buduj plik w tym samym katalogu. Nginx zobaczy starą albo nową całą parę PEM.
    with NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(data)
            pending.flush()
            if web_gid is not None:
                os.fchown(pending.fileno(), -1, web_gid)
                label_for_web(temporary)
            os.fchmod(pending.fileno(), mode)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def verify(directory: Path, certificate: Path) -> None:
    openssl("verify", "-CAfile", str(directory / "ca.crt"), "-no-CApath", "-no-CAstore",
            "-x509_strict", "-purpose", "sslserver", "-verify_hostname", HOSTNAME, str(certificate))


def create_ca(directory: Path, temporary: Path) -> None:
    key, cert = temporary / "ca.key", temporary / "ca.crt"
    openssl("req", "-new", "-x509", "-newkey", "rsa:3072", "-noenc", "-sha256",
            "-days", "3650", "-set_serial", serial(), "-subj", "/CN=RADH Staging Local CA",
            "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-addext", "subjectKeyIdentifier=hash",
            "-keyout", str(key), "-out", str(cert))
    publish(directory / "ca.key", key.read_bytes(), 0o600)
    publish(directory / "ca.crt", cert.read_bytes(), 0o644)


def issue_certificate(directory: Path, temporary: Path, web_gid: int) -> None:
    key = temporary / "server.key"
    request, cert, extensions = (temporary / name for name in ("server.csr", "server.crt", "extensions.cnf"))
    extensions.write_text(
        f"subjectAltName=DNS:{HOSTNAME}\nbasicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
        "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n",
        encoding="ascii",
    )
    openssl("req", "-new", "-newkey", "rsa:2048", "-noenc", "-sha256",
            "-subj", f"/CN={HOSTNAME}", "-keyout", str(key), "-out", str(request))
    openssl("x509", "-req", "-sha256", "-days", str(SERVER_DAYS), "-set_serial", serial(),
            "-in", str(request), "-CA", str(directory / "ca.crt"),
            "-CAkey", str(directory / "ca.key"), "-extfile", str(extensions), "-out", str(cert))
    verify(directory, cert)
    publish(directory / "server" / "server.pem", cert.read_bytes() + key.read_bytes(), 0o440, web_gid)


def configure(directory: Path, action: str, web_gid: int = WEB_GID) -> None:
    import fcntl

    if directory.parent.is_symlink():
        raise TlsError("Katalog nadrzędny TLS nie może być dowiązaniem.")
    if action == "init":
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_mode(directory, stat.S_IFDIR, 0o700)
    # Blokada katalogu serializuje zmiany pary CA i atomowe podmiany plików serwera.
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        with TemporaryDirectory(dir=directory) as work:
            prepare(directory, Path(work), action, web_gid)
    finally:
        os.close(descriptor)


def prepare(directory: Path, temporary: Path, action: str, web_gid: int) -> None:
    key, cert = directory / "ca.key", directory / "ca.crt"
    if action == "init" and not any(os.path.lexists(path) for path in (key, cert)):
        create_ca(directory, temporary)
    if not key.exists() or not cert.exists():
        raise TlsError("Para CA jest niekompletna. Odtwórz ją z kopii zapasowej.")
    require_mode(key, stat.S_IFREG, 0o600)
    require_mode(cert, stat.S_IFREG, 0o644)
    server = directory / "server"
    if not os.path.lexists(server):
        server.mkdir(mode=0o700)
        os.chown(server, -1, web_gid)
        server.chmod(0o750)
    require_mode(server, stat.S_IFDIR, 0o750, web_gid)
    label_for_web(server)
    bundle, hsts = server / "server.pem", server / "hsts.conf"
    for path in (bundle, hsts):
        if os.path.lexists(path):
            require_mode(path, stat.S_IFREG, 0o440, web_gid)
            label_for_web(path)
    if action == "renew" or (action == "init" and not bundle.exists()):
        issue_certificate(directory, temporary, web_gid)
    verify(directory, bundle)
    if action == "enable-hsts":
        publish(hsts, b'https "max-age=300";\n', 0o440, web_gid)
    elif action == "disable-hsts" or not hsts.exists():
        publish(hsts, b"# HSTS off\n", 0o440, web_gid)


def check_expiry(directory: Path) -> int:
    bundle = directory / "server" / "server.pem"
    verify(directory, bundle)
    print(openssl("x509", "-in", str(bundle), "-noout", "-enddate").stdout.strip())
    if openssl("x509", "-in", str(bundle), "-noout", "-checkend", str(WARNING_SECONDS),
               check=False).returncode:
        print("Certyfikat wygaśnie w ciągu 14 dni.", file=sys.stderr)
        return 2
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Obsługa certyfikatu lokalnego stagingu.")
    parser.add_argument("action", choices=("init", "renew", "check", "enable-hsts", "disable-hsts"))
    args = parser.parse_args()
    try:
        if args.action == "check":
            return check_expiry(TLS_DIRECTORY)
        if os.geteuid() != 0:
            raise TlsError("Uruchom przez sudo, aby nadać grupie Nginx (101) dostęp do certyfikatu serwera.")
        configure(TLS_DIRECTORY, args.action)
    except TlsError as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, subprocess.CalledProcessError):
        print("Nie można obsłużyć TLS. Sprawdź pliki CA, ważność certyfikatu, OpenSSL i SELinux.",
              file=sys.stderr)
        return 1
    print("Zapisano konfigurację TLS. Przetestuj Nginx przed przeładowaniem.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
