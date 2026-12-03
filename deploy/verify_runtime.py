"""Raport polityki RADH na podstawie rzeczywistego Docker inspect."""
import argparse
import ipaddress
import json
import os
import re
import stat
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("alice", "bob", "mallory")
SERVICES = ("web", "backend", *ROLES)
MONITORING = ("prometheus", "alertmanager", "ops-metrics", "alert-receiver")
MONITORING_IMAGES = {
    "prometheus": "prom/prometheus:v3.16.0@sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06",
    "alertmanager": "prom/alertmanager:v0.35.1@sha256:4e3d029e69c7f61dd53a2b31a3dc427a2b81736cffca185c0854075e07969e36",
}
MONITORING_CONFIG = {
    "prometheus": ("prometheus.yml", "alerts.yml", "alerts.test.yml"),
    "alertmanager": ("alertmanager.yml",),
}
PROMETHEUS_VOLUME = "prometheus-data-v316"
VOLUME_COMPATIBILITY = "io.radh.prometheus.compatibility"
JOURNALD = {"driver": "journald", "options": {"tag": "radh-staging/{{.Name}}"}}
VARIANTS = ("local", "lan", "staging")
TMPFS = "/tmp:rw,noexec,nosuid,size=16m,mode=1777"


class OpsError(Exception):
    """Komunikat bez surowych danych Dockera."""


def command(args, *, label, env=None, show=False, timeout=None):
    try:
        result = subprocess.run(args, cwd=ROOT, env=env, text=True, timeout=timeout,
                                stdout=None if show else subprocess.PIPE, stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        raise OpsError(f"{label} przekroczyło limit czasu.") from None
    if result.returncode:
        raise OpsError(f"{label} zakończyło się kodem {result.returncode}.")
    return result.stdout


class Compose:
    def __init__(self, variant, project, env_file=None, version=None, *, monitoring=False):
        self.variant, self.project = variant, project
        if monitoring and variant != "staging":
            raise OpsError("Monitoring wymaga wariantu staging.")
        self.monitoring = monitoring
        self.version = version
        self.services = SERVICES + (MONITORING if monitoring else ())
        self.env = os.environ.copy()
        if version is not None:
            self.env["RADH_IMAGE_TAG"] = version
        self.prefix = ["docker", "compose", "-p", project, "-f", "compose.yaml"]
        if variant != "local":
            self.prefix.extend(["-f", f"compose.{variant}.yaml"])
        if monitoring:
            self.prefix.extend(["-f", "compose.monitoring.yaml"])
        if env_file:
            self.prefix.extend(["--env-file", str(env_file)])

    def run(self, *args, show=False, override=()):
        return command([*self.prefix, *override, *args], label=f"Compose {args[0]}", env=self.env, show=show)

    def model(self):
        return json.loads(self.run("config", "--format", "json"))


def docker_json(*args):
    return json.loads(command(["docker", *args], label="Odczyt metadanych Docker"))


def expected_mounts(service, variant, root):
    names = (*ROLES, *(role + ".previous" for role in ROLES)) if service == "backend" else (
        (service,) if service in ROLES else ()
    )
    mounts = {f"/run/secrets/{name}": root / ".local/secrets" / name for name in names}
    if service == "ops-metrics":
        metrics = Path("/var/lib/radh-monitoring")
        mounts[str(metrics)] = metrics
    for name in MONITORING_CONFIG.get(service, ()):
        mounts[f"/etc/{service}/{name}"] = root / "deploy/monitoring" / name
    if service == "web" and variant == "staging":
        mounts["/etc/nginx/radh-tls"] = root / ".local/tls/server"
    return mounts


def service_networks(service):
    if service == "web":
        return {"services", "edge"}
    if service in MONITORING:
        return {"monitoring", "services"} if service == "prometheus" else {"monitoring"}
    return {"services"}


def service_tmpfs(service):
    if service == "alertmanager":
        return "/alertmanager:rw,noexec,nosuid,size=16m,uid=65534,gid=65534,mode=0700"
    if service == "prometheus":
        return "/tmp:rw,noexec,nosuid,size=8m,uid=65534,gid=65534,mode=0700"
    if service in MONITORING:
        return TMPFS.replace("size=16m", "size=8m")
    return TMPFS


def expected_limits(service):
    if service in MONITORING and service != "prometheus":
        return 200_000_000, 64 * 1024**2, 32
    return (
        1_000_000_000 if service == "backend" else 500_000_000,
        {"web": 128, "backend": 512}.get(service, 256) * 1024**2,
        32 if service == "web" else 64,
    )


def expected_user(service):
    if service in MONITORING_IMAGES:
        return "65534:65534"
    return "101:101" if service == "web" else "10001:10001"


def secret_files(volumes):
    return {f"RADH_{Path(dest).name.upper().replace('.', '_')}_TOKEN_FILE": dest
            for dest in volumes if dest.startswith("/run/secrets/")}


def volume_compatible(volume):
    return (volume.get("Driver") == "local" and not volume.get("Options")
            and (volume.get("Labels") or {}).get(VOLUME_COMPATIBILITY) == MONITORING_IMAGES["prometheus"])


def metrics_mount_ok(directory):
    try:
        info = directory.lstat()
        snapshot = (directory / "metrics.prom").lstat()
    except OSError:
        return False
    return (stat.S_ISDIR(info.st_mode) and (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 10001, 0o2750)
            and stat.S_ISREG(snapshot.st_mode) and snapshot.st_nlink == 1
            and (snapshot.st_uid, snapshot.st_gid, stat.S_IMODE(snapshot.st_mode)) == (0, 10001, 0o640)
            and all(item.name == "metrics.prom" or (
                re.fullmatch(r"tmp[a-z0-9_]{8}", item.name) and not item.is_symlink()
            ) for item in directory.iterdir()))


def tls_mount_ok(root):
    directory = root / ".local/tls/server"
    return (directory.is_dir() and directory.resolve() == directory
            and {item.name for item in directory.iterdir()} == {"server.pem", "hsts.conf"}
            and all(item.is_file() and not item.is_symlink() and item.stat().st_nlink == 1
                    for item in directory.iterdir()))


def secret_metadata_ok(mounts):
    for target, path in mounts.items():
        if target.startswith("/run/secrets/"):
            try:
                info = path.lstat()
            except OSError:
                return False
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (10001, 10001, 0o400)):
                return False
    return True


def role_token_env(env):
    return {name: value for name, value in env.items() if name.startswith("RADH_") and "TOKEN" in name}


def safe_staging_service(service, model, root):
    """Odrzuć naruszenie podstawowych granic jeszcze przed uruchomieniem kontenera."""
    spec = model["services"][service]
    env = spec.get("environment", {})
    volumes = expected_mounts(service, "staging", root)
    declared_volumes = spec.get("volumes", [])
    binds = [mount for mount in declared_volumes if mount["type"] == "bind"]
    data_mounts = [mount for mount in declared_volumes if mount["type"] != "bind"]
    expected_data = [{"type": "volume", "source": PROMETHEUS_VOLUME, "target": "/prometheus", "volume": {}}]
    if service != "prometheus":
        expected_data = []
    expected_networks = service_networks(service)
    return (
        spec["user"] == expected_user(service) and spec["read_only"] is True
        and not spec.get("privileged") and spec["cap_drop"] == ["ALL"] and not spec.get("cap_add")
        and spec["security_opt"] == ["no-new-privileges:true"]
        and not any(spec.get(name) for name in (
            "devices", "device_cgroup_rules", "volumes_from", "network_mode", "pid", "ipc", "uts", "userns_mode",
            "env_file", "secrets", "configs", "develop",
        ))
        and set(spec["networks"]) == expected_networks
        and (float(spec["cpus"]) * 10**9, int(spec["mem_limit"]), spec["pids_limit"]) == expected_limits(service)
        and spec["tmpfs"] == [service_tmpfs(service)]
        and data_mounts == expected_data
        and len(binds) == len(volumes)
        and {v["target"]: Path(v["source"]) for v in binds} == volumes
        and all(v.get("read_only") is True
                and v.get("bind", {}).get("propagation", "rprivate") == "rprivate"
                and (service in MONITORING_CONFIG or v.get("bind", {}).get("create_host_path") is False)
                and Path(v["source"]).resolve() == Path(v["source"]) for v in binds)
        and ("monitoring" not in model["networks"] or spec.get("logging") == JOURNALD)
        and role_token_env(env) == secret_files(volumes)
        and (service == "web" or not spec.get("ports"))
    )


def ports_from_model(service):
    return Counter((p["host_ip"], str(p["published"]), f'{p["target"]}/{p.get("protocol", "tcp")}')
                   for p in service.get("ports", []))


def private_v4(value):
    addr = ipaddress.IPv4Address(value)
    return any(addr in ipaddress.IPv4Network(prefix)
               for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def valid_web_ports(ports, variant):
    if any(count != 1 for count in ports.values()):
        return False
    if variant == "staging":
        ips = {ip for ip, _, _ in ports}
        return (len(ips) == 1 and private_v4(next(iter(ips)))
                and {(port, target) for _, port, target in ports} == {("80", "8080/tcp"), ("443", "8443/tcp")})
    loopback = [(port, target) for ip, port, target in ports if ip == "127.0.0.1"]
    if len(loopback) != 1 or loopback[0][1] != "8080/tcp":
        return False
    if variant == "local":
        return len(ports) == 1
    return len(ports) == 2 and all(
        (port, target) == loopback[0] and (ip == "127.0.0.1" or private_v4(ip))
        for ip, port, target in ports
    )


def inspect_service(container, service, variant, model, project, root=ROOT, image_id=None):
    config, host = container["Config"], container["HostConfig"]
    settings = container["NetworkSettings"]
    labels = config.get("Labels") or {}
    expected_networks = {model["networks"][name]["name"]
                         for name in service_networks(service)}
    volumes = expected_mounts(service, variant, root)
    mounts = container.get("Mounts", [])
    binds = [mount for mount in mounts if mount["Type"] == "bind"]
    data_mounts = [mount for mount in mounts if mount["Type"] not in ("tmpfs", "bind")]
    data_ok = not data_mounts
    if service == "prometheus" and len(data_mounts) == 1:
        volume = data_mounts[0]
        data_ok = (volume["Type"], volume.get("Name"), volume["Destination"], volume["RW"]) == (
            "volume", model["volumes"][PROMETHEUS_VOLUME]["name"], "/prometheus", True
        ) and volume.get("Driver") == "local"
    mounted = {mount["Destination"]: Path(mount["Source"]) for mount in binds}
    mount_policy = (
        mounted == volumes and len(binds) == len(volumes)
        and all(mount["Type"] == "bind" and mount["RW"] is False
                and mount.get("Propagation", "") in ("", "rprivate") for mount in binds)
        and all(path.resolve() == path for path in mounted.values())
    )
    env = dict(item.split("=", 1) for item in config.get("Env") or [] if "=" in item)
    destinations = set(volumes) | ({"/prometheus"} if service == "prometheus" else set())
    targets = {mount["Target"] for mount in host.get("Mounts") or [] if mount["Type"] != "tmpfs"}
    tmpfs = host.get("Tmpfs") or {}
    tmp_destination, options = service_tmpfs(service).split(":", 1)
    actual_options = set(tmpfs.get(tmp_destination, "").split(","))
    size = 8 if "size=8m" in options else 16
    if f"size={size * 1024**2}" in actual_options:
        actual_options.remove(f"size={size * 1024**2}")
        actual_options.add(f"size={size}m")
    allowed_ports = ports_from_model(model["services"][service])
    published = Counter((binding["HostIp"], str(binding["HostPort"]), target)
                        for target, values in (settings.get("Ports") or {}).items() for binding in values or [])
    configured = Counter((binding["HostIp"], str(binding["HostPort"]), target)
                         for target, values in (host.get("PortBindings") or {}).items() for binding in values or [])
    services_net = model["networks"]["services"]["name"]
    settings_net = settings["Networks"]
    trusted_proxy = model["services"]["backend"]["environment"]["FORWARDED_ALLOW_IPS"]
    try:
        proxy_valid = str(ipaddress.IPv4Address(trusted_proxy)) == trusted_proxy
    except ValueError:
        proxy_valid = False
    tls_mount_safe = variant != "staging" or service != "web" or tls_mount_ok(root)
    return {
        "tożsamość Compose": labels.get("com.docker.compose.project") == project
            and labels.get("com.docker.compose.service") == service,
        "healthy": container["State"].get("Running") is True
            and (container["State"].get("Health") or {}).get("Status") == "healthy",
        "UID/GID non-root": config.get("User") == expected_user(service),
        "capabilities": host.get("CapDrop") == ["ALL"] and not host.get("CapAdd"),
        "no-new-privileges": (host.get("SecurityOpt") in
                              (["no-new-privileges:true"], ["no-new-privileges"])),
        "read-only i brak privileged": host.get("ReadonlyRootfs") is True and host.get("Privileged") is False,
        "izolacja przestrzeni nazw i urządzeń": host.get("NetworkMode") in expected_networks
            and all(host.get(name, "") in ("", "private") for name in
                    ("PidMode", "IpcMode", "UTSMode", "UsernsMode", "CgroupnsMode"))
            and not any(host.get(name) for name in
                        ("Devices", "DeviceRequests", "DeviceCgroupRules", "VolumesFrom")),
        "CPU/RAM/PID": (host.get("NanoCpus"), host.get("Memory"), host.get("PidsLimit")) == expected_limits(service),
        "tmpfs": set(tmpfs) == {tmp_destination} and actual_options == set(options.split(","))
            and all(m["Destination"] == tmp_destination for m in mounts if m["Type"] == "tmpfs"),
        "sieci i zaufane proxy": proxy_valid and set(settings_net) == expected_networks and (
            settings_net.get(services_net, {}).get("IPAddress") == trusted_proxy
            if service == "web" else env.get("FORWARDED_ALLOW_IPS") == trusted_proxy
            if service == "backend" else True
        ),
        "publikacja portów": published == configured == allowed_ports and not host.get("PublishAllPorts")
            and (valid_web_ports(allowed_ports, variant) if service == "web" else not allowed_ports),
        "wyłącznie dozwolone bindy, bez kodu, docker.sock i CA": mount_policy
            and data_ok and targets <= destinations and tls_mount_safe,
        "journald": "monitoring" not in model["networks"] or host.get("LogConfig") == {
            "Type": "journald", "Config": JOURNALD["options"]
        },
        "wyłącznie przypisane sekrety ról": role_token_env(env) == secret_files(volumes),
        "obraz wydania": image_id is None or container.get("Image") == image_id,
    }


def audit(compose, model=None, image_ids=None):
    model = compose.model() if model is None else model
    ids = command(["docker", "ps", "-aq", "--filter",
                   f"label=com.docker.compose.project={compose.project}"], label="Lista kontenerów").split()
    containers = docker_json("inspect", *ids) if ids else []
    names = compose.services
    expected_networks = {"edge", "services"} | ({"monitoring"} if compose.monitoring else set())
    by_service = {name: [] for name in names}
    others = False
    for item in containers:
        service = (item["Config"].get("Labels") or {}).get("com.docker.compose.service")
        if service in by_service:
            by_service[service].append(item)
        else:
            others = True
    network_checks = {"wyłącznie właściwe usługi": not others and set(model["services"]) == set(names)
                      and all(len(matches) == 1 for matches in by_service.values()),
                      "wyłącznie właściwe sieci": set(model["networks"]) == expected_networks}
    for name in sorted(expected_networks):
        expected_name = model["networks"][name]["name"]
        try:
            networks = docker_json("network", "inspect", expected_name)
        except OpsError:
            networks = []
        net = networks[0] if len(networks) == 1 else {}
        labels = net.get("Labels") or {}
        expected = {item["Id"] for service, matches in by_service.items() if name in service_networks(service)
                    for item in matches if item["State"]["Running"]}
        network_checks[f"sieć {name}"] = (
            net.get("Name") == expected_name and labels.get("com.docker.compose.network") == name
            and labels.get("com.docker.compose.project") == compose.project
            and net.get("Driver") == "bridge" and net.get("Internal") is (name != "edge")
            and set(net.get("Containers") or {}) == expected
        )
    checks = {"projekt": network_checks}
    if compose.monitoring:
        try:
            volumes = docker_json("volume", "inspect", model["volumes"][PROMETHEUS_VOLUME]["name"])
        except OpsError:
            volumes = []
        network_checks["wolumen danych Prometheusa"] = len(volumes) == 1 and volume_compatible(volumes[0])
    for service, matches in by_service.items():
        checks[service] = {"dokładnie jeden kontener": len(matches) == 1}
        if len(matches) == 1:
            reference = model["services"][service]["image"]
            if compose.version and service in MONITORING_IMAGES:
                reference = f"radh-{service}:{compose.version}"
            expected_image = image_ids[service] if image_ids is not None else docker_json(
                "image", "inspect", reference
            )[0]["Id"]
            checks[service].update(inspect_service(
                matches[0], service, compose.variant, model, compose.project,
                image_id=expected_image,
            ))
            checks[service]["metadane plików poświadczeń"] = secret_metadata_ok(
                expected_mounts(service, compose.variant, ROOT)
            )
            if service == "ops-metrics":
                checks[service]["metadane snapshotu metryk"] = metrics_mount_ok(Path("/var/lib/radh-monitoring"))
    passed = all(all(results.values()) for results in checks.values())
    for name, results in checks.items():
        for label, ok in results.items():
            print(f"{name}: {'PASS' if ok else 'FAIL'} {label}")
    return {"project": compose.project, "variant": compose.variant, "monitoring": compose.monitoring, "passed": passed,
            "images": {name: matches[0]["Image"] for name, matches in by_service.items() if len(matches) == 1},
            "at": datetime.now(timezone.utc).isoformat(), "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=VARIANTS, default="staging")
    parser.add_argument("--project")
    parser.add_argument("--monitoring", action="store_true")
    parser.add_argument("--version")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    env_file = args.env_file or (Path(".env.staging") if args.variant == "staging" else None)
    try:
        project = args.project or ("radh-staging" if args.variant == "staging" else "radh-local")
        report = audit(Compose(args.variant, project, env_file, args.version, monitoring=args.monitoring))
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 0 if report["passed"] else 1
    except OpsError as error:
        raise SystemExit(f"FAIL: {error}") from None
    except (OSError, KeyError, TypeError, ValueError):
        raise SystemExit("FAIL: nie można odczytać danych runtime lub zapisać raportu.") from None


if __name__ == "__main__":
    raise SystemExit(main())
