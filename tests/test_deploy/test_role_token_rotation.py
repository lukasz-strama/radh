"""Jednostkowy kontrakt rotacji plików bez uruchamiania Compose."""

import os
import stat

import pytest

from deploy import rotate_role_token as rotation


@pytest.fixture
def secrets_dir(tmp_path, monkeypatch):
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr(rotation, "DIRECTORY_UID", os.getuid())
    monkeypatch.setattr(rotation, "RUNTIME_UID", os.getuid())
    monkeypatch.setattr(rotation, "RUNTIME_GID", os.getgid())
    for index, role in enumerate(rotation.ROLES):
        current = directory / role
        current.write_text(chr(65 + index) * 43 + "\n")
        current.chmod(0o400)
        previous = directory / (role + ".previous")
        previous.touch(mode=0o400)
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
    result = rotation.rotate_files(
        secrets_dir, "mallory", 1, now=lambda: 1000,
        token_factory=lambda _: "Z" * 43,
    )
    assert result == 1001
    for name in ("mallory", "mallory.previous"):
        assert stat.S_IMODE((secrets_dir / name).stat().st_mode) == 0o400
