"""Kontrolowana rotacja tokenu jednej roli bez restartu usług i ujawniania sekretów."""

from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time


ROLES = ("alice", "bob", "mallory")
TOKEN = re.compile(rb"[A-Za-z0-9_-]{43}\n?")
PREVIOUS = re.compile(rb"([A-Za-z0-9_-]{43}) ([0-9]{1,12})\n?")
MAX_GRACE_SECONDS = 60
DIRECTORY_UID = 0
RUNTIME_UID = RUNTIME_GID = 10001


class RotationError(RuntimeError):
    pass


def _validate_directory(directory: Path) -> None:
    if directory.is_symlink():
        raise RotationError("Katalog sekretów nie może być dowiązaniem.")
    try:
        info = directory.stat()
    except OSError:
        raise RotationError("Katalog sekretów jest niedostępny.") from None
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != DIRECTORY_UID
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise RotationError("Katalog sekretów wymaga root:root i trybu 0700.")


def _open_secure(path: Path, *, writable: bool = False) -> int:
    flags = os.O_WRONLY if writable else os.O_RDONLY
    try:
        fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode))
                    != (RUNTIME_UID, RUNTIME_GID, 0o400)):
                raise RotationError("Plik sekretu wymaga 10001:10001, trybu 0400 i jednego dowiązania.")
        except (OSError, RotationError):
            os.close(fd)
            raise
        return fd
    except OSError:
        raise RotationError("Nie można bezpiecznie otworzyć pliku sekretu.") from None


def _read(path: Path) -> bytes:
    fd = _open_secure(path)
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(129)
    if len(raw) > 128:
        raise RotationError("Plik sekretu przekracza dozwolony rozmiar.")
    return raw


def _write(path: Path, data: bytes) -> None:
    if len(data) > 128:
        raise RotationError("Plik sekretu przekracza dozwolony rozmiar.")
    fd = _open_secure(path, writable=True)
    try:
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(data)
            stream.flush()
            # Zachowujemy inode widziany przez istniejące bind mounty.
            os.ftruncate(fd, len(data))
            os.fsync(fd)
    except OSError:
        raise RotationError("Nie można zapisać pliku sekretu.") from None
    finally:
        os.close(fd)


def _current_token(path: Path) -> bytes:
    raw = _read(path)
    if TOKEN.fullmatch(raw) is None:
        raise RotationError("Bieżący token roli ma niepoprawny format.")
    return raw.strip()


def _previous(path: Path) -> tuple[bytes, int] | None:
    raw = _read(path)
    if not raw:
        return None
    match = PREVIOUS.fullmatch(raw)
    if match is None:
        raise RotationError("Poprzedni token roli ma niepoprawny format.")
    return match[1], int(match[2])


def _all_active(directory: Path, timestamp: int) -> set[bytes]:
    tokens = [_current_token(directory / role) for role in ROLES]
    if len(set(tokens)) != len(ROLES):
        raise RotationError("Bieżące tokeny ról muszą być unikalne.")
    active = set(tokens)
    for role in ROLES:
        previous = _previous(directory / (role + ".previous"))
        if previous is not None and previous[1] > timestamp:
            if previous[0] in active and previous[0] != _current_token(directory / role):
                raise RotationError("Aktywne tokeny ról muszą być unikalne.")
            active.add(previous[0])
    return active


def rotate_files(
    directory: Path,
    role: str,
    grace_seconds: int,
    *,
    now=time.time,
    token_factory=secrets.token_urlsafe,
) -> int:
    if (role not in ROLES or type(grace_seconds) is not int
            or not 1 <= grace_seconds <= MAX_GRACE_SECONDS):
        raise RotationError("Rola lub okres przejściowy są niepoprawne.")
    _validate_directory(directory)
    current_path = directory / role
    previous_path = directory / (role + ".previous")
    old = _current_token(current_path)
    existing = _previous(previous_path)
    timestamp = int(now())
    if existing is not None and existing[1] > timestamp:
        raise RotationError("Poprzednia rotacja tej roli nadal trwa.")
    used = _all_active(directory, timestamp)
    new = token_factory(32).encode("ascii")
    while new in used or TOKEN.fullmatch(new) is None:
        new = token_factory(32).encode("ascii")
    valid_until = timestamp + grace_seconds
    # Najpierw zapisujemy fallback. Jeśli proces zostanie przerwany przed zmianą
    # current, backend ignoruje duplikat tej samej roli i zachowuje dostępność.
    _write(previous_path, old + b" " + str(valid_until).encode("ascii") + b"\n")
    _write(current_path, new + b"\n")
    return valid_until


def revoke_files(directory: Path, role: str) -> None:
    if role not in ROLES:
        raise RotationError("Niepoprawna rola.")
    _validate_directory(directory)
    _current_token(directory / role)
    _previous(directory / (role + ".previous"))
    _write(directory / (role + ".previous"), b"")


def rotation_status(directory: Path, role: str, *, now=time.time) -> str:
    if role not in ROLES:
        raise RotationError("Niepoprawna rola.")
    _validate_directory(directory)
    _current_token(directory / role)
    previous = _previous(directory / (role + ".previous"))
    if previous is None:
        return "brak okresu przejściowego"
    remaining = previous[1] - int(now())
    return f"aktywny jeszcze {remaining} s" if remaining > 0 else "wygasły; można wyczyścić"


def _signal(services: tuple[str, ...], files: list[str], repository: Path) -> None:
    command = ["docker", "compose"]
    for filename in files:
        command.extend(("-f", filename))
    command.extend(("kill", "-s", "HUP", *services))
    try:
        subprocess.run(
            command, cwd=repository, check=True, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        raise RotationError("Nie udało się przeładować poświadczeń w usługach.") from None


def _compose(files: list[str]) -> list[str]:
    command = ["docker", "compose"]
    for filename in files:
        command.extend(("-f", filename))
    return command


def _probe_program(expected_status: int) -> str:
    return (
        "import sys,urllib.error,urllib.request;"
        "t=sys.stdin.readline().strip();"
        "r=urllib.request.Request('http://127.0.0.1:8000/internal/v1/dh/sessions',"
        "headers={'Authorization':'Bearer '+t});"
        "\ntry: urllib.request.urlopen(r,timeout=2)"
        "\nexcept urllib.error.HTTPError as e: raise SystemExit(0 if e.code=="
        + str(expected_status) + " else 1)"
        "\nexcept Exception: raise SystemExit(1)"
        "\nraise SystemExit(1)"
    )


def _probe_backend(token: bytes, expected_status: int, files: list[str], repository: Path) -> None:
    """Sprawdź auth na prywatnym listenerze; token idzie przez stdin, nie argv/env."""

    program = _probe_program(expected_status)
    command = _compose(files) + ["exec", "-T", "backend", "python", "-c", program]
    for _ in range(20):
        try:
            result = subprocess.run(
                command, cwd=repository, input=token + b"\n",
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError:
            break
        if result.returncode == 0:
            return
        time.sleep(0.1)
    raise RotationError("Backend nie potwierdził bezpiecznego przeładowania poświadczeń.")


def main() -> int:
    repository = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Rotacja tokenów ról RADH.")
    parser.add_argument("action", choices=("rotate", "reload", "revoke", "status"))
    parser.add_argument("role", choices=ROLES)
    parser.add_argument("--grace-seconds", type=int, default=MAX_GRACE_SECONDS)
    parser.add_argument("-f", "--file", action="append", default=[])
    args = parser.parse_args()
    directory = repository / ".local" / "secrets"
    if os.geteuid() != 0:
        raise RotationError("Uruchom skrypt przez sudo.")
    _validate_directory(directory)
    lock_path = directory / ".rotation.lock"
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "rotate":
            deadline = rotate_files(directory, args.role, args.grace_seconds)
            current = _current_token(directory / args.role)
            previous = _previous(directory / (args.role + ".previous"))
            assert previous is not None
            _signal(("backend",), args.file, repository)
            _probe_backend(current, 400, args.file, repository)
            _signal((args.role,), args.file, repository)
            print(f"Rotacja {args.role} rozpoczęta; poprzedni token wygaśnie o {deadline} UTC epoch.")
        elif args.action == "reload":
            current = _current_token(directory / args.role)
            _signal(("backend",), args.file, repository)
            _probe_backend(current, 400, args.file, repository)
            _signal((args.role,), args.file, repository)
            print(f"Poświadczenia roli {args.role} zostały ponownie przeładowane.")
        elif args.action == "revoke":
            current = _current_token(directory / args.role)
            previous = _previous(directory / (args.role + ".previous"))
            # Najpierw potwierdź current i przełącz węzeł; potem odrzuć previous.
            _signal(("backend",), args.file, repository)
            _probe_backend(current, 400, args.file, repository)
            _signal((args.role,), args.file, repository)
            revoke_files(directory, args.role)
            _signal(("backend",), args.file, repository)
            _probe_backend(current, 400, args.file, repository)
            if previous is not None and previous[0] != current:
                _probe_backend(previous[0], 401, args.file, repository)
            print(f"Poprzedni token roli {args.role} został odwołany.")
        else:
            print(f"{args.role}: {rotation_status(directory, args.role)}")
    except BlockingIOError:
        raise RotationError("Inna rotacja jest w toku.") from None
    finally:
        os.close(fd)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RotationError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
