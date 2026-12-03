"""Budowanie, weryfikacja i przywracanie zestawów obrazów stagingowych."""

import argparse
import hashlib
import json
import os
import re
import tarfile
from contextlib import contextmanager
from datetime import datetime, timezone
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path
from tempfile import NamedTemporaryFile

from deploy.smoke import Client, SmokeError, create_session, run_smoke
from deploy.verify_runtime import ROOT, ROLES, SERVICES, Compose, OpsError, audit, command, docker_json
from deploy.verify_runtime import (
    MONITORING, MONITORING_CONFIG, MONITORING_IMAGES, PROMETHEUS_VOLUME, VOLUME_COMPATIBILITY,
    expected_mounts, metrics_mount_ok, ports_from_model, safe_staging_service, secret_metadata_ok,
    tls_mount_ok, valid_web_ports, volume_compatible,
)
from deploy.monitoring_checks import verify_monitoring

STORAGE = ROOT / ".local/releases"
PROJECT = "radh-staging"
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
REVISION = re.compile(r"[0-9a-f]{40}")
EPOCH = re.compile(r"[0-9a-f]{32}")
VERSION = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
VARIANTS = {"runtime": "runtime", "web": "staging"}
SCHEMA = 2


def service_images(monitoring):
    names = SERVICES + (MONITORING if monitoring else ())
    return {name: name if name == "web" or name in MONITORING_IMAGES else "runtime" for name in names}


def require(condition, message):
    if not condition:
        raise OpsError(message)


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True).encode() + b"\n")
        name = Path(temp.name)
    name.replace(path)


def read_json(path):
    return json.loads(path.read_bytes())


def reference(kind, version):
    return f"radh-{kind}:{version}"


def compose_fingerprint(model, *, include_extensions=False):
    # Compose zwraca też sekcje x-* z szablonami zawierającymi tagi obrazów.
    # Rozwinięte ustawienia usług są już w services i podlegają porównaniu.
    runtime = {key: value for key, value in model.items() if include_extensions or not key.startswith("x-")}
    runtime["services"] = {
        name: {key: value for key, value in service.items() if key not in ("image", "build")}
        for name, service in model["services"].items()
    }
    return digest(runtime)


def check_compose_fingerprint(manifest, model):
    matches = (
        compose_fingerprint(model),
        compose_fingerprint(model, include_extensions=True),
    )
    require(manifest["compose_sha256"] in matches,
            "Model Compose różni się od manifestu. Przywróć zgodną, nadal zatwierdzoną konfigurację stagingu.")


def stage_model(compose, version):
    model = compose.model()
    services = model["services"]
    require(set(services) == set(compose.services), "Model stagingu zawiera nieoczekiwany zestaw usług.")
    mapping = service_images(compose.monitoring)
    for name in compose.services:
        kind = mapping[name]
        service = services[name]
        expected_build = None
        if name in SERVICES:
            expected_build = {"context": str(ROOT), "dockerfile": f"deploy/{kind}.Dockerfile"}
            if kind == "web":
                expected_build["target"] = "staging"
        require(service["image"] == MONITORING_IMAGES.get(kind, reference(kind, version))
                and service.get("build") == expected_build,
                "Model zawiera nieoczekiwany obraz lub nadpisuje instrukcje budowania stagingu.")
        require(safe_staging_service(name, model, ROOT), f"Konfiguracja {name} narusza politykę stagingu.")
    networks = model["networks"]
    names = {"edge", "services"} | ({"monitoring"} if compose.monitoring else set())
    require(set(networks) == names and all(
        network.get("internal", False) is (name != "edge")
        and network.get("driver", "bridge") == "bridge" and not network.get("external")
        and network["name"] == f"{compose.project}_{name}"
        for name, network in networks.items()
    ), "Niepoprawne sieci stagingu.")
    volume = {"name": f"{compose.project}_{PROMETHEUS_VOLUME}",
              "labels": {VOLUME_COMPATIBILITY: MONITORING_IMAGES["prometheus"]}}
    require(model.get("volumes", {}) == ({PROMETHEUS_VOLUME: volume} if compose.monitoring else {}),
            "Niepoprawna konfiguracja wolumenu Prometheusa.")
    trusted_proxy = services["web"]["networks"]["services"]["ipv4_address"]
    require(services["backend"]["environment"]["FORWARDED_ALLOW_IPS"] == trusted_proxy,
            "Backend musi ufać wyłącznie adresowi web w sieci services.")
    ports = ports_from_model(services["web"])
    require(valid_web_ports(ports, "staging"), "Niepoprawna publikacja portów stagingu.")
    flags = {services[role]["environment"].get("RADH_DIAGNOSTICS") for role in ROLES}
    require(flags in ({"0"}, {"1"}), "Ustaw wspólną wartość RADH_DIAGNOSTICS=0 albo 1.")
    return model, next(iter(ports))[0], flags == {"1"}


def base_images():
    refs = set()
    for kind in VARIANTS:
        stages = set()
        for line in (ROOT / f"deploy/{kind}.Dockerfile").read_text().splitlines():
            if line.startswith("FROM "):
                _, image, keyword, stage = line.split()
                require(keyword == "AS", "Każdy etap Dockerfile musi mieć nazwę.")
                if image not in stages:
                    require(re.fullmatch(r"[a-z0-9.:-]+@sha256:[0-9a-f]{64}", image),
                            "Obraz bazowy nie jest przypięty przez digest.")
                    refs.add(image)
                stages.add(stage)
    require(len(refs) == 3, "Nieoczekiwany zestaw obrazów bazowych.")
    return sorted(refs)


def image_metadata(image, kind, manifest):
    if kind not in MONITORING_IMAGES:
        labels = image.get("Config", {}).get("Labels") or {}
        fields = {"version": "version", "revision": "git_sha", "created": "built_at"}
        require(all(labels.get(f"org.opencontainers.image.{label}") == manifest[field]
                    for label, field in fields.items())
                and labels.get("io.radh.image.variant") == VARIANTS[kind],
                "Metadane OCI lub wariant obrazu nie pasują do wydania stagingowego.")
    image_id = image["Id"]
    require(IMAGE_ID.fullmatch(image_id) and image["Os"] == "linux"
            and image["Architecture"] in ("amd64", "arm64"), "Niepoprawna tożsamość lub platforma obrazu.")
    return {"reference": reference(kind, manifest["version"]), "id": image_id,
            "platform": f'linux/{image["Architecture"]}', "repo_digests": sorted(image.get("RepoDigests") or [])}


def listed_images():
    return set(command(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"],
                       label="Lista lokalnych obrazów").splitlines())


def inspect_image(ref):
    images = docker_json("image", "inspect", ref)
    require(len(images) == 1, "Nie można jednoznacznie ustalić lokalnego obrazu.")
    return images[0]


def check_images(manifest):
    for kind, expected in manifest["images"].items():
        actual = image_metadata(inspect_image(expected["reference"]), kind, manifest)
        require(all(actual[key] == expected[key] for key in ("reference", "id", "platform")),
                "Lokalny obraz jest inny niż w manifeście.")


def manifest_path(version):
    return STORAGE / f"{version}.json"


def receipt_path(version):
    return STORAGE / f"{version}.verified.json"


def monitoring_integrity(monitoring):
    return {f"deploy/monitoring/{name}": file_digest(ROOT / "deploy/monitoring" / name)
            for names in MONITORING_CONFIG.values() for name in names} if monitoring else {}


def load_manifest(version, *, monitoring=False, verified=False):
    manifest = read_json(manifest_path(version))
    require(manifest["schema"] == SCHEMA,
            "Nieobsługiwany schemat wydania. Zbuduj nowy zestaw ze wsparciem rotacji tokenów.")
    mapping = service_images(monitoring)
    require(manifest["variant"] == ("monitoring" if monitoring else "basic")
            and manifest["services"] == mapping, "Manifest ma niezgodny wariant lub zestaw usług.")
    require(manifest["version"] == version and REVISION.fullmatch(manifest["git_sha"])
            and set(manifest["images"]) == set(mapping.values())
            and all(record.get("source") == MONITORING_IMAGES.get(kind)
                    for kind, record in manifest["images"].items())
            and all(record["reference"] == reference(kind, version) and IMAGE_ID.fullmatch(record["id"])
                    and record["platform"] in ("linux/amd64", "linux/arm64")
                    for kind, record in manifest["images"].items()), "Niepoprawny manifest zestawu.")
    require(len({record["platform"] for record in manifest["images"].values()}) == 1,
            "Obrazy wydania muszą być zbudowane dla tej samej platformy.")
    if verified:
        receipt = read_json(receipt_path(version))
        require(receipt["manifest_sha256"] == digest(manifest) and receipt["runtime"]["passed"] is True
                and receipt["smoke"] == "PASS"
                and receipt["monitoring"] == ("PASS" if monitoring else "NOT RUN"), "Brak udokumentowanej weryfikacji tego zestawu.")
    return manifest


def build(compose, version):
    require(not manifest_path(version).exists() and not receipt_path(version).exists(),
            "Wersja już istnieje. Wybierz inny identyfikator.")
    require(not command(["git", "status", "--porcelain"], label="Stan drzewa Git").strip(),
            "Przed budowaniem wersji zatwierdź wszystkie pliki źródłowe.")
    revision = command(["git", "rev-parse", "HEAD"], label="Git SHA").strip()
    require(REVISION.fullmatch(revision), "Niepoprawny Git SHA.")
    mapping = service_images(compose.monitoring)
    kinds = tuple(dict.fromkeys(mapping.values()))
    refs = {reference(kind, version) for kind in kinds}
    require(not refs & listed_images(), "Co najmniej jeden tag tej wersji już istnieje.")
    model, _, _ = stage_model(compose, version)
    manifest = {"schema": SCHEMA, "version": version, "git_sha": revision, "built_at": timestamp(),
                "variant": "monitoring" if compose.monitoring else "basic", "services": mapping,
                "monitoring_config": monitoring_integrity(compose.monitoring),
                "compose_sha256": compose_fingerprint(model), "base_images": base_images()}
    if compose.monitoring:
        for kind, source in MONITORING_IMAGES.items():
            command(["docker", "pull", source], label=f"Pobranie przypiętego obrazu {kind}", show=True)
            command(["docker", "tag", source, reference(kind, version)], label=f"Tag zestawu {kind}")
    compose.run("build", "--build-arg", f"RADH_VERSION={version}", "--build-arg", f"RADH_REVISION={revision}",
                "--build-arg", f'RADH_CREATED={manifest["built_at"]}', "backend", "web", show=True)
    require(not command(["git", "status", "--porcelain"], label="Stan drzewa Git").strip()
            and command(["git", "rev-parse", "HEAD"], label="Git SHA").strip() == revision,
            "Źródła zmieniły się podczas budowania. Zestaw wymaga ponownego zbudowania pod nową wersją.")
    manifest["images"] = {kind: image_metadata(inspect_image(reference(kind, version)), kind, manifest)
                          for kind in kinds}
    for kind in MONITORING_IMAGES.keys() & manifest["images"].keys():
        manifest["images"][kind]["source"] = MONITORING_IMAGES[kind]
    require(len({record["platform"] for record in manifest["images"].values()}) == 1,
            "Obrazy wydania muszą być zbudowane dla tej samej platformy.")
    write_json(manifest_path(version), manifest)
    print(f"Zapisano manifest zestawu {version}.")


def backend_epoch(client):
    _, _, headers = client.request("GET", "/api/v2/dh/nodes", retry=False)
    epoch = headers.get("X-Backend-Epoch", "")
    require(EPOCH.fullmatch(epoch), "Niepoprawna epoka koordynatora.")
    return epoch


@contextmanager
def local_image_override(compose, manifest):
    if not compose.monitoring:
        yield []
        return
    overrides = {"services": {name: {"image": manifest["images"][name]["reference"]}
                              for name in MONITORING_IMAGES}}
    with NamedTemporaryFile(mode="wb", suffix=".json") as file:
        file.write(canonical(overrides))
        file.flush()
        yield ["-f", file.name]


def verify_existing_volume(compose, model):
    if not compose.monitoring:
        return
    expected = model["volumes"][PROMETHEUS_VOLUME]
    name = expected["name"]
    names = command(["docker", "volume", "ls", "--format", "{{.Name}}"], label="Lista wolumenów").splitlines()
    if name in names:
        volume, = docker_json("volume", "inspect", name)
        require(volume_compatible(volume),
                "Istniejący wolumen Prometheusa ma niepotwierdzoną zgodność. Skonsultuj migrację danych.")


def deployment_preflight(compose, manifest, model):
    check_compose_fingerprint(manifest, model)
    require(manifest["monitoring_config"] == monitoring_integrity(compose.monitoring),
            "Treść konfiguracji monitoringu różni się od manifestu.")
    require(all(secret_metadata_ok(expected_mounts(name, "staging", ROOT)) for name in compose.services),
            "Pliki poświadczeń wymagają 10001:10001/0400. Uruchom init_secrets.py przed wdrożeniem.")
    require(tls_mount_ok(ROOT), "Mount web musi zawierać wyłącznie pliki serwera TLS i HSTS.")
    if compose.monitoring:
        require(metrics_mount_ok(Path("/var/lib/radh-monitoring")),
                "Utwórz chroniony snapshot metryk przed wdrożeniem monitoringu.")
    existing = set(compose.run("ps", "--all", "--format", "{{.Service}}").splitlines())
    require(existing <= set(compose.services), "Projekt zawiera usługi spoza wybranego wariantu stagingu.")
    verify_existing_volume(compose, model)
    check_images(manifest)


def audit_release(compose, manifest, model):
    ids = {service: manifest["images"][kind]["id"] for service, kind in manifest["services"].items()}
    runtime = audit(compose, model, ids)
    require(runtime["passed"], "Kontrola runtime nie przeszła.")
    return runtime


def save_verification(compose, manifest, model, client, address, ca_file, runtime, diagnostics, session_reset):
    run_smoke(client, diagnostics)
    if compose.monitoring:
        verify_monitoring(compose, address, ca_file)
        verify_existing_volume(compose, model)
        require(manifest["monitoring_config"] == monitoring_integrity(True),
                "Konfiguracja monitoringu zmieniła się podczas weryfikacji.")
    version = manifest["version"]
    write_json(receipt_path(version), {"manifest_sha256": digest(manifest), "checked_at": timestamp(),
                                      "runtime": runtime, "smoke": "PASS", "diagnostics": diagnostics,
                                      "session_reset": session_reset,
                                      "monitoring": "PASS" if compose.monitoring else "NOT RUN"})
    print(f"PASS staging używa zweryfikowanego zestawu {version}.")


def verify_running(compose, version, ca_file):
    manifest = load_manifest(version, monitoring=compose.monitoring)
    model, address, diagnostics = stage_model(compose, version)
    deployment_preflight(compose, manifest, model)
    runtime = audit_release(compose, manifest, model)
    client = Client("https://radh.test", ca_file, address)
    save_verification(compose, manifest, model, client, address, ca_file, runtime, diagnostics, "NOT RUN")


def deploy(compose, version, ca_file, *, rollback):
    manifest = load_manifest(version, monitoring=compose.monitoring, verified=rollback)
    model, address, diagnostics = stage_model(compose, version)
    deployment_preflight(compose, manifest, model)
    client = Client("https://radh.test", ca_file, address)
    old_epoch = None
    probe = None
    try:
        try:
            old_epoch = backend_epoch(client)
            probe = create_session(client, old_epoch, "normal")
            client.request("GET", probe[0], token=probe[1], retry=False)
        except (SmokeError, OpsError, KeyError, TypeError):
            if probe is not None:
                raise
            print("NOT RUN utrata sesji: poprzedni koordynator nie udostępnił sesji kontrolnej.")
        with local_image_override(compose, manifest) as override:
            compose.run("up", "-d", "--no-build", "--pull", "never", "--force-recreate",
                        "--wait", "--wait-timeout", "90", show=True, override=override)
        runtime = audit_release(compose, manifest, model)
        if probe:
            require(backend_epoch(client) != old_epoch, "Epoka koordynatora nie uległa zmianie.")
            client.request("GET", probe[0], token=probe[1], expected=(404,), retry=False)
            print("PASS zmiana epoki i odrzucenie starego poświadczenia sesji.")
        save_verification(compose, manifest, model, client, address, ca_file, runtime, diagnostics,
                          "PASS" if probe else "NOT RUN")
    finally:
        if probe:
            try:
                client.request("DELETE", probe[0], token=probe[1], expected=(204, 404, 410), retry=False)
            except SmokeError:
                print("Nie można posprzątać własnej sesji kontrolnej; zadziała TTL.")


def archive_reference(name):
    return name.removeprefix("docker.io/library/")


def docker_archive_configs(archive):
    configs = {}
    with archive.extractfile("manifest.json") as index:
        for entry in json.load(index):
            refs = entry["RepoTags"]
            require(len(refs) == 1, "Archiwum zawiera nieoczekiwane tagi.")
            reference = archive_reference(refs[0])
            require(reference not in configs, "Archiwum zawiera powtórzony tag.")
            with archive.extractfile(entry["Config"]) as config:
                configs[reference] = "sha256:" + hashlib.file_digest(config, "sha256").hexdigest()
    return configs


def oci_archive_blob(archive, identifier):
    require(IMAGE_ID.fullmatch(identifier), "Niepoprawny digest rekordu OCI.")
    member = archive.getmember("blobs/sha256/" + identifier.removeprefix("sha256:"))
    require(member.isfile() and member.size <= 1024**2, "Niepoprawny rozmiar metadanych OCI.")
    with archive.extractfile(member) as stream:
        content = stream.read()
    require("sha256:" + hashlib.sha256(content).hexdigest() == identifier,
            "Digest zapisanych metadanych OCI jest niezgodny.")
    return json.loads(content)


def oci_runtime_config(archive, identifier, platform):
    target = oci_archive_blob(archive, identifier)
    if "manifests" in target:
        system, architecture = platform.split("/")
        candidates = [
            item for item in target["manifests"]
            if item.get("platform", {}).get("os") == system
            and item.get("platform", {}).get("architecture") == architecture
        ]
        require(len(candidates) == 1, "Indeks OCI nie zawiera jednoznacznego obrazu dla platformy.")
        target = oci_archive_blob(archive, candidates[0]["digest"])
    return target["config"]["digest"]


def validate_archive(path, manifest):
    expected = {record["reference"]: record for record in manifest["images"].values()}
    with tarfile.open(path, "r:*") as archive:
        configs = docker_archive_configs(archive)
        require(configs.keys() == expected.keys(), "Archiwum nie zawiera dokładnego zestawu obrazów z manifestu.")
        try:
            index = archive.extractfile("index.json")
        except KeyError:
            index = None
        targets = {}
        if index is not None:
            with index:
                for entry in json.load(index)["manifests"]:
                    name = archive_reference(entry["annotations"]["io.containerd.image.name"])
                    require(name not in targets, "Indeks OCI zawiera powtórzony tag.")
                    targets[name] = entry["digest"]
            require(targets.keys() == expected.keys(), "Indeks OCI nie zawiera dokładnego zestawu tagów.")
        for name, record in expected.items():
            # Klasyczny magazyn używa skrótu konfiguracji, containerd skrótu deskryptora obrazu.
            if targets:
                require(oci_runtime_config(archive, targets[name], record["platform"]) == configs[name],
                        "Indeksy Docker i OCI wskazują różne konfiguracje obrazu.")
            require(record["id"] in (configs[name], targets.get(name)),
                    "Archiwum nie zawiera dokładnego zestawu obrazów z manifestu.")


def archive_images(version, *, importing, monitoring=False):
    manifest = load_manifest(version, monitoring=monitoring, verified=True)
    archive = STORAGE / f"{version}.tar"
    checksum = STORAGE / f"{version}.tar.sha256"
    if importing:
        require(checksum.read_text().strip() == file_digest(archive), "Suma SHA-256 archiwum jest niezgodna.")
        validate_archive(archive, manifest)
        existing = listed_images()
        for record in manifest["images"].values():
            ref = record["reference"]
            require(ref not in existing or inspect_image(ref)["Id"] == record["id"],
                    "Import nadpisałby lokalny tag wskazujący inny obraz.")
        command(["docker", "image", "load", "--input", str(archive)], label="Import obrazów")
        check_images(manifest)
    else:
        require(not archive.exists() and not checksum.exists(), "Archiwum lub suma kontrolna już istnieje.")
        check_images(manifest)
        with NamedTemporaryFile(dir=STORAGE) as temp:
            path = Path(temp.name)
            command(["docker", "image", "save", "--output", str(path),
                     *(record["reference"] for record in manifest["images"].values())], label="Eksport obrazów")
            validate_archive(path, manifest)
            sha = file_digest(path)
            os.link(path, archive)
        checksum.write_text(sha + "\n")
    print(f"PASS {'import' if importing else 'eksport'} zestawu {version}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env.staging"))
    parser.add_argument("--ca-file", type=Path)
    parser.add_argument("--monitoring", action="store_true")
    parser.add_argument("action", choices=("build", "deploy", "verify", "rollback", "export", "import"))
    parser.add_argument("version")
    args = parser.parse_args()
    require(VERSION.fullmatch(args.version) and args.version not in ("local", "latest", "staging"),
            "Podaj unikalną wersję złożoną z małych liter ASCII, cyfr, kropek, myślników lub podkreśleń.")
    os.umask(0o077)
    STORAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(STORAGE.resolve() == STORAGE and STORAGE.stat().st_mode & 0o077 == 0,
            "Katalog wersji musi być prywatny i nie może być dowiązaniem.")
    with (STORAGE / ".lock").open("a") as lock:
        try:
            flock(lock, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            raise OpsError("Trwa już inna operacja na zestawie stagingowym.") from None
        compose = Compose("staging", PROJECT, args.env_file.resolve(), args.version, monitoring=args.monitoring)
        if args.action == "build":
            build(compose, args.version)
        elif args.action in ("deploy", "verify", "rollback"):
            require(args.ca_file is not None, "Wymagany --ca-file z publicznym certyfikatem lokalnego CA.")
            if args.action == "verify":
                verify_running(compose, args.version, args.ca_file)
            else:
                deploy(compose, args.version, args.ca_file, rollback=args.action == "rollback")
        else:
            archive_images(args.version, importing=args.action == "import", monitoring=args.monitoring)


if __name__ == "__main__":
    try:
        main()
    except (OpsError, SmokeError) as error:
        raise SystemExit(f"FAIL: {error}") from None
    except (OSError, KeyError, TypeError, ValueError, tarfile.TarError):
        raise SystemExit("FAIL: nieprawidłowe dane operacji lub brak dostępu do plików.") from None
