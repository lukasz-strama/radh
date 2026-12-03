"""Sprawdza rzeczywiste certyfikaty OpenSSL i politykę klienta smoke."""

import os
import ssl
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from deploy import smoke, staging_tls

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Staging używa uprawnień VM Linux.")


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    directory = tmp_path_factory.mktemp("staging") / "tls"
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(staging_tls, "SELINUX_ENFORCE", directory / "no-selinux")
        staging_tls.configure(directory, "init", os.getgid())
    return directory


def test_san_chain_and_hsts_default(tls):
    pem = tls / "server" / "server.pem"
    assert "DNS:radh.test" in staging_tls.openssl(
        "x509", "-noout", "-in", str(pem), "-ext", "subjectAltName",
    ).stdout
    staging_tls.verify(tls, pem)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(pem)
    with pytest.raises(subprocess.CalledProcessError):
        staging_tls.openssl("verify", "-CAfile", str(tls / "ca.crt"),
                            "-verify_hostname", "other.test", str(pem))
    assert stat.S_IMODE((tls / "ca.key").stat().st_mode) == 0o600
    assert stat.S_IMODE(tls.stat().st_mode) == 0o700
    assert stat.S_IMODE(pem.parent.stat().st_mode) == 0o750
    assert stat.S_IMODE(pem.stat().st_mode) == 0o440
    assert pem.stat().st_gid == os.getgid()
    assert {path.name for path in pem.parent.iterdir()} == {"server.pem", "hsts.conf"}
    assert (pem.parent / "hsts.conf").read_text() == "# HSTS off\n"
    assert staging_tls.check_expiry(tls) == 0


def test_certificate_passes_strict_smoke_handshake(tls):
    ca = tls / "ca.crt"
    pem = tls / "server" / "server.pem"
    context = smoke.Client("https://radh.test", ca, "192.168.56.20").tls_context
    context.verify_flags |= ssl.VERIFY_X509_STRICT
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(pem)
    client_in, client_out, server_in, server_out = (ssl.MemoryBIO() for _ in range(4))
    client = context.wrap_bio(client_in, client_out, server_hostname="radh.test")
    server = server_context.wrap_bio(server_in, server_out, server_side=True)
    pending = {client, server}
    for _ in range(20):
        for peer, source, target in ((client, client_out, server_in), (server, server_out, client_in)):
            if peer in pending:
                try:
                    peer.do_handshake()
                except ssl.SSLWantReadError:
                    pass
                else:
                    pending.remove(peer)
            if source.pending:
                target.write(source.read())
        if not pending:
            break
    assert not pending
    assert client.getpeercert()["subjectAltName"] == (("DNS", "radh.test"),)


def test_init_renew_and_expiry(tls, tmp_path, monkeypatch, capsys):
    directory = tmp_path / "tls"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr(staging_tls, "SELINUX_ENFORCE", tmp_path / "no-selinux")
    for name in ("ca.crt", "ca.key"):
        copy = directory / name
        copy.write_bytes((tls / name).read_bytes())
        copy.chmod(stat.S_IMODE((tls / name).stat().st_mode))
    ca = (directory / "ca.crt").read_bytes()
    ca_key = (directory / "ca.key").read_bytes()
    staging_tls.configure(directory, "init", os.getgid())
    pem = directory / "server" / "server.pem"
    old_serial = staging_tls.openssl("x509", "-noout", "-serial", "-in", str(pem)).stdout
    staging_tls.configure(directory, "init", os.getgid())
    assert staging_tls.openssl("x509", "-noout", "-serial", "-in", str(pem)).stdout == old_serial
    staging_tls.configure(directory, "enable-hsts", os.getgid())
    hsts = pem.parent / "hsts.conf"
    assert hsts.read_text() == 'https "max-age=300";\n'
    monkeypatch.setattr(staging_tls, "SERVER_DAYS", 7)
    staging_tls.configure(directory, "renew", os.getgid())
    assert staging_tls.openssl("x509", "-noout", "-serial", "-in", str(pem)).stdout != old_serial
    assert (directory / "ca.crt").read_bytes() == ca
    assert (directory / "ca.key").read_bytes() == ca_key
    assert hsts.read_text() == 'https "max-age=300";\n'
    assert staging_tls.check_expiry(directory) == 2
    captured = capsys.readouterr()
    assert "14 dni" in captured.err
    assert "notAfter=" in captured.out
    staging_tls.configure(directory, "disable-hsts", os.getgid())
    assert hsts.read_text() == "# HSTS off\n"


def test_refuses_partial_ca_without_overwriting(tmp_path):
    directory = tmp_path / "tls"
    directory.mkdir(mode=0o700)
    key = directory / "ca.key"
    key.write_bytes(b"test marker")
    key.chmod(0o600)
    with pytest.raises(staging_tls.TlsError, match="niekompletna"):
        staging_tls.configure(directory, "init", os.getgid())
    assert key.read_bytes() == b"test marker"
    assert not (directory / "ca.crt").exists()


def test_relabels_only_the_web_directory(monkeypatch, tmp_path):
    files = []
    directory = tmp_path / "tls"
    enforce = tmp_path / "enforce"
    enforce.touch()
    original_run = subprocess.run

    def run(arguments, **kwargs):
        if arguments[0] == "chcon":
            files.append(Path(arguments[-1]))
        else:
            return original_run(arguments, **kwargs)

    monkeypatch.setattr(staging_tls, "SELINUX_ENFORCE", enforce)
    monkeypatch.setattr(staging_tls.subprocess, "run", run)
    staging_tls.configure(directory, "init", os.getgid())
    server = directory / "server"
    assert server in files and any(path.parent == server for path in files)
    assert all(path == server or path.parent == server for path in files)


@pytest.mark.parametrize(("url", "address"), [
    ("https://radh.test", "8.8.8.8"),
    ("https://radh.test", "0.0.0.0"),
    ("https://radh.test", "fd00::1"),
    ("https://proxy.test", "192.168.56.20"),
    ("https://radh.test:8443", "192.168.56.20"),
    ("http://192.168.56.20", "192.168.56.20"),
])
def test_smoke_rejects_addresses_outside_the_contract(tls, url, address):
    with pytest.raises(smoke.SmokeError):
        smoke.Client(url, tls / "ca.crt", address)


def test_smoke_trust_and_pinned_connection(tls, monkeypatch):
    assert smoke.Client("http://127.0.0.1:8080").tls_context is None
    with pytest.raises(smoke.SmokeError):
        smoke.Client("https://radh.test", staging_ip="192.168.56.20")
    client = smoke.Client("https://radh.test", tls / "ca.crt", "192.168.56.20")
    assert client.tls_context.verify_mode == ssl.CERT_REQUIRED
    assert client.tls_context.check_hostname
    connection = smoke.StagingConnection("radh.test", staging_ip=client.staging_ip,
                                         context=client.tls_context, timeout=5)
    dummy_socket = object()

    def socket_to(address, timeout):
        assert address == ("192.168.56.20", 443)
        assert timeout == 5
        return dummy_socket

    def wrap(sock, *, server_hostname):
        assert sock is dummy_socket and server_hostname == "radh.test"
        return dummy_socket

    monkeypatch.setattr(smoke.socket, "create_connection", socket_to)
    monkeypatch.setattr(client.tls_context, "wrap_socket", wrap)
    connection.connect()
