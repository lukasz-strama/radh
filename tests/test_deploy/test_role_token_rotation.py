"""Jednostkowy kontrakt rotacji plików bez uruchamiania Compose."""

import os
import stat
from types import SimpleNamespace

import pytest

from deploy import rotate_role_token as rotation


@pytest.fixture
def secrets_dir(tmp_path, monkeypatch):
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr(rotation, "DIRECTORY_UID", os.getuid())
    monkeypatch.setattr(rotation, "RUNTIME_UID", os.getuid())
    monkeypatch.setattr(rotation, "RUNTIME_GID", os.getgid())
    paths = set()
    for index, role in enumerate(rotation.ROLES):
        current = directory / role
        current.write_text(chr(65 + index) * 43 + "\n")
        current.chmod(0o400)
        previous = directory / (role + ".previous")
        previous.touch(mode=0o400)
        paths.update((current, previous))

    original_open = os.open

    def open_as_operator(path, flags, *args, **kwargs):
        try:
            return original_open(path, flags, *args, **kwargs)
        except PermissionError:
            if (path not in paths or not flags & os.O_WRONLY
                    or not path.is_file() or path.is_symlink()
                    or stat.S_IMODE(path.stat().st_mode) != 0o400):
                raise
            # Atrapa wyłącznie otwarcia do zapisu w katalogu testowym.
            # Produkcyjny fstat po otwarciu widzi ponownie tryb 0400.
            path.chmod(0o600)
            try:
                return original_open(path, flags, *args, **kwargs)
            finally:
                path.chmod(0o400)

    # Podmień referencję w module rotacji, aby pytest i biblioteka standardowa
    # nadal korzystały z prawdziwych operacji systemowych.
    monkeypatch.setattr(rotation, "os", SimpleNamespace(**(vars(os) | {"open": open_as_operator})))
    return directory


def test_rotate_all_roles_and_revoke_old_token(secrets_dir):
    for index, role in enumerate(rotation.ROLES):
        old = rotation._current_token(secrets_dir / role)
        new = chr(78 + index) * 43
        deadline = rotation.rotate_files(
            secrets_dir, role, 60, now=lambda: 1000,
            token_factory=lambda _size, value=new: value,
        )
        assert deadline == 1060
        assert rotation._current_token(secrets_dir / role) == new.encode()
        assert rotation._previous(secrets_dir / (role + ".previous")) == (old, 1060)
        assert rotation.rotation_status(secrets_dir, role, now=lambda: 1001) == "aktywny jeszcze 59 s"
        rotation.revoke_files(secrets_dir, role)
        assert rotation._previous(secrets_dir / (role + ".previous")) is None


def test_refuses_overlap_and_insecure_files(secrets_dir):
    rotation.rotate_files(
        secrets_dir, "alice", 30, now=lambda: 1000,
        token_factory=lambda _: "N" * 43,
    )
    with pytest.raises(rotation.RotationError, match="nadal trwa"):
        rotation.rotate_files(secrets_dir, "alice", 30, now=lambda: 1001)
    (secrets_dir / "bob").chmod(0o600)
    with pytest.raises(rotation.RotationError, match="0400"):
        rotation.rotate_files(secrets_dir, "bob", 30, now=lambda: 1000)


def test_secret_files_remain_protected_and_no_token_is_returned(secrets_dir):
    names = ("mallory", "mallory.previous")
    inodes = {name: (secrets_dir / name).stat().st_ino for name in names}
    result = rotation.rotate_files(
        secrets_dir, "mallory", 1, now=lambda: 1000,
        token_factory=lambda _: "Z" * 43,
    )
    assert result == 1001
    for name in names:
        info = (secrets_dir / name).stat()
        assert stat.S_IMODE(info.st_mode) == 0o400
        assert (info.st_uid, info.st_gid, info.st_ino) == (os.getuid(), os.getgid(), inodes[name])


@pytest.mark.parametrize("kind", ["mode", "symlink", "hardlink"])
def test_rejected_write_preserves_existing_content(secrets_dir, kind):
    path = secrets_dir / "alice"
    target = path
    original = path.read_bytes()
    if kind == "mode":
        path.chmod(0o600)
    elif kind == "symlink":
        target = secrets_dir / "bob"
        original = target.read_bytes()
        path.unlink()
        path.symlink_to(target)
    elif kind == "hardlink":
        target = secrets_dir / "alias"
        target.hardlink_to(path)

    reason = "otworzyć" if kind == "symlink" else "0400 i jednego dowiązania"
    with pytest.raises(rotation.RotationError, match=reason):
        rotation._write(path, b"")
    assert target.read_bytes() == original
    assert path.read_bytes() == original


def test_open_closes_descriptor_when_fstat_fails(secrets_dir, monkeypatch):
    descriptors = []
    original_fstat = os.fstat

    def fail_fstat(fd):
        descriptors.append(fd)
        raise OSError("błąd testowy")

    monkeypatch.setattr(rotation.os, "fstat", fail_fstat)
    assert os.fstat is original_fstat
    with pytest.raises(rotation.RotationError, match="otworzyć"):
        rotation._open_secure(secrets_dir / "alice")
    assert len(descriptors) == 1
    with pytest.raises(OSError):
        original_fstat(descriptors[0])
