"""Kontrole manifestu, archiwum i raportu bez uruchamiania Dockera."""

import copy
import hashlib
import io
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from deploy import release, smoke, verify_runtime as runtime

PROJECT = "radh-staging"
DIGEST = "sha256:" + "a" * 64
REVISION = "b" * 40


def runtime_fixture(service, root):
    services, edge = PROJECT + "_services", PROJECT + "_edge"
    model = {"networks": {"services": {"name": services}, "edge": {"name": edge}},
             "services": {service: {}, "backend": {"environment": {"FORWARDED_ALLOW_IPS": "172.30.119.10"}}}}
    volumes = runtime.expected_mounts(service, "staging", root)
    options = dict(CapDrop=["ALL"], SecurityOpt=["no-new-privileges:true"], ReadonlyRootfs=True,
                   Privileged=False, NetworkMode=services, Tmpfs={"/tmp": "rw,noexec,nosuid,size=16m,mode=1777"})
    options["NanoCpus"], options["Memory"], options["PidsLimit"] = {
        "web": (500_000_000, 128 * 1024**2, 32),
        "backend": (1_000_000_000, 512 * 1024**2, 64),
    }.get(service, (500_000_000, 256 * 1024**2, 64))
    networks = {services: {"IPAddress": "172.30.119.10" if service == "web" else "172.30.119.11"}}
    bindings = {}
    if service == "web":
        tls_dir = root / ".local/tls/server"
        tls_dir.mkdir(parents=True)
        for name in ("server.pem", "hsts.conf"):
            (tls_dir / name).touch()
        networks[edge] = {}
        model["services"]["web"]["ports"] = [
            {"host_ip": "192.168.56.20", "published": str(port), "target": target}
            for port, target in ((80, 8080), (443, 8443))
        ]
        bindings = {f"{port}/tcp": [{"HostIp": "192.168.56.20", "HostPort": str(host)}]
                    for host, port in ((80, 8080), (443, 8443))}
    env = [f"{name}={path}" for name, path in runtime.secret_files(volumes).items()]
    if service == "backend":
        env.append("FORWARDED_ALLOW_IPS=172.30.119.10")
    options["PortBindings"] = bindings
    return {
        "Image": DIGEST,
        "Config": {"User": "101:101" if service == "web" else "10001:10001", "Env": env,
                   "Labels": {"com.docker.compose.project": PROJECT, "com.docker.compose.service": service}},
        "State": {"Running": True, "Health": {"Status": "healthy"}},
        "HostConfig": options,
        "Mounts": [{"Source": str(path), "Destination": dest, "RW": False, "Type": "bind"}
                   for dest, path in volumes.items()],
        "NetworkSettings": {"Networks": networks, "Ports": bindings},
    }, model


@pytest.mark.parametrize("service", runtime.SERVICES)
def test_runtime_contract_for_each_service(tmp_path, service):
    container, model = runtime_fixture(service, tmp_path)
    assert all(runtime.inspect_service(container, service, "staging", model, PROJECT, tmp_path, DIGEST).values())


@pytest.mark.parametrize(("patch", "label"), [
    ({"Config": {"User": "0:0"}}, "UID/GID non-root"),
    ({"Config": {"Env": ["RADH_BOB_TOKEN_FILE=/x"]}}, "wyłącznie przypisane sekrety ról"),
    ({"HostConfig": {"Privileged": True}}, "read-only i brak privileged"),
    ({"HostConfig": {"CapAdd": ["NET_ADMIN"]}}, "capabilities"),
    ({"HostConfig": {"SecurityOpt": ["no-new-privileges", "seccomp=unconfined"]}}, "no-new-privileges"),
    ({"HostConfig": {"NetworkMode": "host"}}, "izolacja przestrzeni nazw i urządzeń"),
    ({"HostConfig": {"Memory": 0}}, "CPU/RAM/PID"),
    ({"HostConfig": {"Tmpfs": {"/tmp": "rw,exec,nosuid,size=16m,mode=1777"}}}, "tmpfs"),
    ({"HostConfig": {"PublishAllPorts": True}}, "publikacja portów"),
    ({"Mounts": [{"Type": "bind", "Destination": "/var/run/docker.sock",
                  "Source": "/var/run/docker.sock", "RW": True}]},
     "wyłącznie dozwolone bindy, bez kodu, docker.sock i CA"),
    ({"State": {"Health": {"Status": "unhealthy"}}}, "healthy"),
])
def test_runtime_reports_hardening_violations(tmp_path, patch, label):
    container, model = runtime_fixture("backend", tmp_path)
    for section, value in patch.items():
        if isinstance(value, dict):
            container[section].update(value)
        else:
            container[section] = value
    checks = runtime.inspect_service(container, "backend", "staging", model, PROJECT, tmp_path, DIGEST)
    assert not checks[label]


def test_runtime_rejects_ca_in_tls_mount(tmp_path):
    container, model = runtime_fixture("web", tmp_path)
    (tmp_path / ".local/tls/server/ca.key").touch()
    checks = runtime.inspect_service(container, "web", "staging", model, PROJECT, tmp_path, DIGEST)
    assert not checks["wyłącznie dozwolone bindy, bez kodu, docker.sock i CA"]


def test_runtime_report_fails_for_absent_services_and_networks(monkeypatch, capsys):
    model = {"networks": {network: {"name": f"{PROJECT}_{network}"}
                          for network in ("edge", "services")}}
    model["services"] = dict.fromkeys(runtime.SERVICES)

    def missing_network(*_args):
        raise runtime.OpsError("Brak sieci.")

    monkeypatch.setattr(runtime, "command", lambda *args, **kwargs: "")
    monkeypatch.setattr(runtime, "docker_json", missing_network)
    report = runtime.audit(SimpleNamespace(project=PROJECT, variant="staging", services=runtime.SERVICES, monitoring=False), model)
    assert not report["passed"]
    assert report["images"] == {}
    assert report["checks"]["projekt"]["sieć services"] is False
    assert all(not report["checks"][service]["dokładnie jeden kontener"] for service in runtime.SERVICES)
    assert "mallory: FAIL" in capsys.readouterr().out


def test_compose_compatibility_hash_covers_mounts_limits_and_networks():
    original = {"services": {"web": {"image": "radh-web:a", "build": {"target": "staging"},
                                     "user": "101:101", "mem_limit": "134217728",
                                     "volumes": [{"source": "/tls", "read_only": True}]}},
                "networks": {"services": {"internal": True}}}
    candidate = copy.deepcopy(original)
    candidate["services"]["web"].update(image="radh-web:b", build={"updated": True})
    assert release.compose_fingerprint(candidate) == release.compose_fingerprint(original)
    candidate["services"]["web"]["volumes"][0]["source"] = "/wrong-path"
    assert release.compose_fingerprint(candidate) != release.compose_fingerprint(original)


def test_compose_fingerprint_ignores_extension_templates_with_interpolated_nested_tags():
    original = {
        "services": {"backend": {"image": "radh-runtime:rc-a", "read_only": True}},
        "x-runtime": {"image": "radh-runtime:rc-a", "read_only": True},
        "x-node": {"image": "radh-runtime:rc-a"},
        "networks": {"services": {"internal": True}},
    }
    candidate = copy.deepcopy(original)
    for service in (candidate["services"]["backend"], candidate["x-runtime"], candidate["x-node"]):
        service["image"] = "radh-runtime:rc-b"
    assert release.compose_fingerprint(original) == release.compose_fingerprint(candidate)
    assert release.compose_fingerprint(original, include_extensions=True) != release.compose_fingerprint(
        candidate, include_extensions=True
    )

    for model in (original, candidate):
        manifest = {"compose_sha256": release.compose_fingerprint(model, include_extensions=True)}
        release.check_compose_fingerprint(manifest, model)
        changed = copy.deepcopy(model)
        changed["services"]["backend"]["read_only"] = False
        with pytest.raises(runtime.OpsError, match="Model Compose różni się"):
            release.check_compose_fingerprint(manifest, changed)


def test_declines_http_web_artifact():
    manifest = {"version": "rc-a", "git_sha": REVISION, "built_at": "2026-12-03T11:00:00+00:00"}
    image = {"Config": {"Labels": {
        "org.opencontainers.image.version": manifest["version"],
        "org.opencontainers.image.revision": manifest["git_sha"],
        "org.opencontainers.image.created": manifest["built_at"],
        "io.radh.image.variant": "staging",
    }}, "Id": DIGEST, "Architecture": "amd64", "Os": "linux"}
    assert release.image_metadata(image, "web", manifest)["repo_digests"] == []
    image["Config"]["Labels"]["io.radh.image.variant"] = "local"
    with pytest.raises(runtime.OpsError, match="wariant"):
        release.image_metadata(image, "web", manifest)


def make_archive(path, configs, extra_tag=False, extra_members=None):
    entries = []
    with tarfile.open(path, "w") as archive:
        def add(name, value):
            member = tarfile.TarInfo(name)
            member.size = len(value)
            archive.addfile(member, io.BytesIO(value))

        for index, (tag, content) in enumerate(configs.items()):
            config = f"config{index}.json"
            add(config, content)
            entries.append({"Config": config, "RepoTags": [tag]})
        if extra_tag:
            entries[0]["RepoTags"].append("different:tag")
        add("manifest.json", json.dumps(entries).encode())
        for name, value in (extra_members or {}).items():
            add(name, value)


def test_archive_checks_both_configs_and_exact_tags(tmp_path):
    configs = {"radh-runtime:a": b'{"a":1}', "radh-web:a": b'{"b":2}'}
    manifest = {"images": {name: {"reference": tag, "id": "sha256:" + hashlib.sha256(config).hexdigest()}
                          for name, (tag, config) in zip(("runtime", "web"), configs.items())}}
    path = tmp_path / "example.tar"
    make_archive(path, configs)
    release.validate_archive(path, manifest)
    make_archive(path, configs, extra_tag=True)
    with pytest.raises(runtime.OpsError, match="tagi"):
        release.validate_archive(path, manifest)
    configs["radh-web:a"] = b'{"x":3}'
    make_archive(path, configs)
    with pytest.raises(runtime.OpsError, match="dokładnego zestawu"):
        release.validate_archive(path, manifest)


@pytest.mark.parametrize("index_targets", [False, True])
def test_archive_checks_containerd_targets_and_legacy_configs(tmp_path, index_targets):
    configs = {"radh-runtime:a": b'{"a":1}', "radh-web:a": b'{"b":2}'}
    members, descriptors, records = {}, [], {}

    def blob(record):
        body = json.dumps(record).encode()
        identifier = hashlib.sha256(body).hexdigest()
        members["blobs/sha256/" + identifier] = body
        return "sha256:" + identifier

    for kind, (tag, config) in zip(("runtime", "web"), configs.items()):
        config_id = "sha256:" + hashlib.sha256(config).hexdigest()
        target = blob({"config": {"digest": config_id}})
        if index_targets:
            target = blob({"manifests": [
                {"digest": target, "platform": {"os": "linux", "architecture": "amd64"}},
                {"digest": "sha256:" + "f" * 64, "platform": {"os": "unknown", "architecture": "unknown"}},
            ]})
        descriptors.append({"digest": target, "annotations": {"io.containerd.image.name": "docker.io/library/" + tag}})
        records[kind] = {"reference": tag, "id": target, "platform": "linux/amd64"}
    members["index.json"] = json.dumps({"manifests": descriptors}).encode()
    path = tmp_path / "oci.tar"
    manifest = {"images": records}
    make_archive(path, configs, extra_members=members)
    release.validate_archive(path, manifest)

    configs["radh-web:a"] = b'{"x":3}'
    make_archive(path, configs, extra_members=members)
    with pytest.raises(runtime.OpsError, match="różne konfiguracje"):
        release.validate_archive(path, manifest)


def test_archive_rejects_extra_oci_tags_even_with_matching_docker_index(tmp_path):
    configs = {"radh-runtime:a": b'{"a":1}', "radh-web:a": b'{"b":2}'}
    records = {name: {"reference": tag, "id": "sha256:" + hashlib.sha256(config).hexdigest(),
                      "platform": "linux/amd64"}
               for name, (tag, config) in zip(("runtime", "web"), configs.items())}
    others = {"manifests": [{"digest": records["web"]["id"],
                             "annotations": {"io.containerd.image.name": "docker.io/library/extra:tag"}}]}
    path = tmp_path / "extra.tar"
    make_archive(path, configs, extra_members={"index.json": json.dumps(others).encode()})
    with pytest.raises(runtime.OpsError, match="dokładnego zestawu tagów"):
        release.validate_archive(path, {"images": records})


def test_rollback_requires_matched_receipt_before_compose_or_docker(tmp_path, monkeypatch):
    manifest = {"schema": release.SCHEMA, "variant": "basic", "services": release.service_images(False),
                "version": "rc-a", "git_sha": REVISION,
                "images": {name: {"reference": f"radh-{name}:rc-a", "id": DIGEST, "platform": "linux/amd64"}
                           for name in ("runtime", "web")}}
    monkeypatch.setattr(release, "STORAGE", tmp_path)
    release.write_json(release.manifest_path("rc-a"), manifest)
    release.write_json(release.receipt_path("rc-a"),
                       {"manifest_sha256": "0"*64, "runtime": {"passed": True}, "smoke": "PASS"})
    with pytest.raises(runtime.OpsError, match="Brak udokumentowanej weryfikacji"):
        release.deploy(SimpleNamespace(monitoring=False), "rc-a", Path("ca.crt"), rollback=True)


def test_ops_uses_complete_local_pair_and_marks_good_after_smoke(tmp_path, monkeypatch):
    manifest = {"version": "rc-a", "images": {"web": {"id": DIGEST}, "runtime": {"id": "sha256:"+"b"*64}},
                "services": release.service_images(False)}
    model = {"services": {}}
    manifest["compose_sha256"] = release.compose_fingerprint(model)
    monkeypatch.setattr(release, "STORAGE", tmp_path)
    monkeypatch.setattr(release, "load_manifest", lambda version, *, monitoring, verified: manifest if verified else None)
    monkeypatch.setattr(release, "stage_model", lambda *_args: (model, "192.168.56.20", False))
    monkeypatch.setattr(release, "deployment_preflight", lambda *_args: None)
    calls = []

    class Client:
        def __init__(self, *_args):
            pass

        def request(self, method, path, **kwargs):
            calls.append((method, path, kwargs.get("expected")))

    monkeypatch.setattr(release, "Client", Client)
    epochs = iter(("a"*32, "b"*32))
    monkeypatch.setattr(release, "backend_epoch", lambda _client: next(epochs))
    monkeypatch.setattr(release, "create_session", lambda *_args: ("/session", "private"))

    def audit(_compose, _model, ids):
        assert ids == {service: manifest["images"]["web" if service == "web" else "runtime"]["id"]
                       for service in runtime.SERVICES}
        return {"passed": True}

    def smoke(*_args):
        assert not release.receipt_path("rc-a").exists()

    monkeypatch.setattr(release, "audit", audit)
    monkeypatch.setattr(release, "run_smoke", smoke)
    compose = SimpleNamespace(monitoring=False, run=lambda *args, **kwargs: calls.append(args))
    release.deploy(compose, "rc-a", Path("ca.crt"), rollback=True)
    assert calls == [
        ("GET", "/session", None),
        ("up", "-d", "--no-build", "--pull", "never", "--force-recreate", "--wait", "--wait-timeout", "90"),
        ("GET", "/session", (404,)),
        ("DELETE", "/session", (204, 404, 410)),
    ]
    report = release.read_json(release.receipt_path("rc-a"))
    assert report["session_reset"] == report["smoke"] == "PASS"
    assert "private" not in repr(report)


def test_verify_running_does_not_recreate_services(monkeypatch):
    manifest, model, runtime_report = {}, {}, {"passed": True}
    compose = SimpleNamespace(monitoring=True)
    monkeypatch.setattr(release, "load_manifest", lambda *_args, **_kwargs: manifest)
    monkeypatch.setattr(release, "stage_model", lambda *_args: (model, "192.168.56.20", False))
    monkeypatch.setattr(release, "deployment_preflight", lambda *_args: None)
    monkeypatch.setattr(release, "audit_release", lambda *_args: runtime_report)
    monkeypatch.setattr(release, "Client", lambda *_args: object())
    verified = []
    monkeypatch.setattr(release, "save_verification", lambda *args: verified.append(args))
    release.verify_running(compose, "rc-a", Path("ca.crt"))
    assert len(verified) == 1
    assert verified[0][-3:] == (runtime_report, False, "NOT RUN")


def test_signed_smoke_retries_only_an_exchange_without_substitution(monkeypatch, capsys):
    results = iter((False, False, True))
    modes = []

    def exchange(_client, _epoch, mode, _diagnostics):
        modes.append(mode)
        return next(results)

    monkeypatch.setattr(smoke, "signed_exchange", exchange)
    smoke.verify_signed(None, "e"*32, False)
    assert modes == ["normal", "mitm", "mitm"]
    assert "próba 1/3 bez zmiany" in capsys.readouterr().out


def test_signed_smoke_aborts_after_detection_of_a_security_regression(monkeypatch):
    modes = []

    def exchange(_client, _epoch, mode, _diagnostics):
        modes.append(mode)
        if mode == "mitm":
            raise smoke.SmokeError("Podmieniony transkrypt został zaakceptowany.")
        return False

    monkeypatch.setattr(smoke, "signed_exchange", exchange)
    with pytest.raises(smoke.SmokeError, match="zaakceptowany"):
        smoke.verify_signed(None, "e"*32, False)
    assert modes == ["normal", "mitm"]


def test_backend_and_nodes_have_only_their_assigned_secret_files(tmp_path):
    backend = runtime.expected_mounts("backend", "staging", tmp_path)
    assert set(backend) == {f"/run/secrets/{role}{suffix}" for role in runtime.ROLES for suffix in ("", ".previous")}
    assert runtime.secret_files(backend)["RADH_ALICE_PREVIOUS_TOKEN_FILE"] == "/run/secrets/alice.previous"
    for role in runtime.ROLES:
        assert set(runtime.expected_mounts(role, "staging", tmp_path)) == {f"/run/secrets/{role}"}


@pytest.mark.parametrize("service", runtime.MONITORING)
def test_monitoring_runtime_enforces_networks_mounts_and_image(tmp_path, service):
    container, model = runtime_fixture(service, tmp_path)
    monitoring_net = PROJECT + "_monitoring"
    model["networks"]["monitoring"] = {"name": monitoring_net}
    container["NetworkSettings"]["Networks"][monitoring_net] = {}
    if service != "prometheus":
        del container["NetworkSettings"]["Networks"][PROJECT + "_services"]
    host = container["HostConfig"]
    host["NetworkMode"] = monitoring_net
    host["NanoCpus"], host["Memory"], host["PidsLimit"] = runtime.expected_limits(service)
    destination, options = runtime.service_tmpfs(service).split(":", 1)
    host["Tmpfs"] = {destination: options}
    host["LogConfig"] = {"Type": "journald", "Config": runtime.JOURNALD["options"]}
    container["Config"]["User"] = runtime.expected_user(service)
    if service == "prometheus":
        volume_name = f"{PROJECT}_{runtime.PROMETHEUS_VOLUME}"
        model["volumes"] = {runtime.PROMETHEUS_VOLUME: {"name": volume_name}}
        container["Mounts"].append({"Type": "volume", "Destination": "/prometheus", "RW": True,
                                    "Name": volume_name, "Driver": "local"})
    def checks(expected):
        return runtime.inspect_service(container, service, "staging", model, PROJECT, tmp_path, expected)
    assert all(checks(DIGEST).values())
    assert not checks("sha256:" + "d" * 64)["obraz wydania"]
    container["NetworkSettings"]["Networks"][PROJECT + "_edge"] = {}
    assert not checks(DIGEST)["sieci i zaufane proxy"]
    container["Mounts"].append({"Type": "bind", "Destination": "/run/secrets/alice",
                                "Source": str(tmp_path / "secret"), "RW": False})
    assert not checks(DIGEST)["wyłącznie dozwolone bindy, bez kodu, docker.sock i CA"]


def test_rejects_legacy_and_wrong_variant_manifests(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "STORAGE", tmp_path)
    path = release.manifest_path("rc-a")
    release.write_json(path, {"schema": 1})
    with pytest.raises(runtime.OpsError, match="rotacji tokenów"):
        release.load_manifest("rc-a")
    release.write_json(path, {"schema": release.SCHEMA, "variant": "basic"})
    with pytest.raises(runtime.OpsError, match="niezgodny wariant"):
        release.load_manifest("rc-a", monitoring=True)


@pytest.mark.parametrize("monitoring", [False, True])
def test_rejects_unexpected_service_before_deployment(monitoring):
    names = runtime.SERVICES + (runtime.MONITORING if monitoring else ())
    model = {"services": dict.fromkeys((*names, "unexpected"))}
    compose = SimpleNamespace(services=names, model=lambda: model)
    with pytest.raises(runtime.OpsError, match="nieoczekiwany zestaw"):
        release.stage_model(compose, "rc-a")


def test_monitoring_archive_requires_all_four_local_images(tmp_path):
    configs = {f"radh-{kind}:rc-a": kind.encode() for kind in ("runtime", "web", *runtime.MONITORING_IMAGES)}
    manifest = {"images": {tag.split(":")[0]: {
        "reference": tag, "id": "sha256:" + hashlib.sha256(body).hexdigest(),
    } for tag, body in configs.items()}}
    path = tmp_path / "monitoring.tar"
    make_archive(path, configs)
    release.validate_archive(path, manifest)
    del configs["radh-alertmanager:rc-a"]
    make_archive(path, configs)
    with pytest.raises(runtime.OpsError, match="dokładnego zestawu obrazów"):
        release.validate_archive(path, manifest)


def test_mount_loss_and_volume_compatibility(tmp_path):
    container, model = runtime_fixture("backend", tmp_path)
    container["Mounts"] = [mount for mount in container["Mounts"]
                           if mount["Destination"] != "/run/secrets/mallory.previous"]
    assert not runtime.inspect_service(container, "backend", "staging", model, PROJECT, tmp_path)[
        "wyłącznie dozwolone bindy, bez kodu, docker.sock i CA"
    ]
    assert not runtime.volume_compatible({"Driver": "local", "Labels": {}})
    assert runtime.volume_compatible({"Driver": "local", "Labels": {
        runtime.VOLUME_COMPATIBILITY: runtime.MONITORING_IMAGES["prometheus"],
    }})
