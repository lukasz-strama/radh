"""Raport polityki RADH na podstawie rzeczywistego Docker inspect."""
import argparse
import ipaddress
import json
import os
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("alice", "bob", "mallory")
SERVICES = ("web", "backend", *ROLES)
VARIANTS = ("local", "lan", "staging")
TMPFS = "/tmp:rw,noexec,nosuid,size=16m,mode=1777"


class OpsError(Exception):
    """Komunikat bez surowych danych Dockera."""


def command(args, *, label, env=None, show=False):
    result = subprocess.run(args, cwd=ROOT, env=env, text=True,
                            stdout=None if show else subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise OpsError(f"{label} zakończyło się kodem {result.returncode}.")
    return result.stdout


class Compose:
    def __init__(self, variant, project, env_file=None, version=None):
        self.variant, self.project = variant, project
        self.env = os.environ.copy()
        if version is not None:
            self.env["RADH_IMAGE_TAG"] = version
        self.prefix = ["docker", "compose", "-p", project, "-f", "compose.yaml"]
        if variant != "local":
            self.prefix.extend(["-f", f"compose.{variant}.yaml"])
        if env_file:
            self.prefix.extend(["--env-file", str(env_file)])

    def run(self, *args, show=False):
        return command([*self.prefix, *args], label=f"Compose {args[0]}", env=self.env, show=show)

    def model(self):
        return json.loads(self.run("config", "--format", "json"))


def docker_json(*args):
    return json.loads(command(["docker", *args], label="Odczyt metadanych Docker"))


def expected_mounts(service, variant, root):
    roles = ROLES if service == "backend" else (service,) if service in ROLES else ()
    mounts = {f"/run/secrets/{role}": root / ".local/secrets" / role for role in roles}
    if service == "web" and variant == "staging":
        mounts["/etc/nginx/radh-tls"] = root / ".local/tls/server"
    return mounts


def expected_limits(service):
    return (
        1_000_000_000 if service == "backend" else 500_000_000,
        {"web": 128, "backend": 512}.get(service, 256) * 1024**2,
        32 if service == "web" else 64,
    )


def expected_user(service):
    return "101:101" if service == "web" else "10001:10001"


def secret_files(volumes):
    return {f"RADH_{dest.rsplit('/', 1)[1].upper()}_TOKEN_FILE": dest for dest in volumes
            if dest.startswith("/run/secrets/")}


def role_token_env(env):
    return {name: value for name, value in env.items() if name.startswith("RADH_") and "TOKEN" in name}


def safe_staging_service(service, model, root):
    """Odrzuć naruszenie podstawowych granic jeszcze przed uruchomieniem kontenera."""
    spec = model["services"][service]
    env = spec.get("environment", {})
    volumes = expected_mounts(service, "staging", root)
    declared_volumes = spec.get("volumes", [])
    expected_networks = {"edge", "services"} if service == "web" else {"services"}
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
        and spec["tmpfs"] == [TMPFS]
        and len(declared_volumes) == len(volumes)
        and {v["target"]: Path(v["source"]) for v in declared_volumes} == volumes
        and all(v["type"] == "bind" and v.get("read_only") is True
                and v.get("bind", {}).get("create_host_path") is False
                and Path(v["source"]).resolve() == Path(v["source"]) for v in declared_volumes)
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
                         for name in (("services", "edge") if service == "web" else ("services",))}
    volumes = expected_mounts(service, variant, root)
    binds = [mount for mount in container.get("Mounts", []) if mount["Type"] != "tmpfs"]
    mounted = {mount["Destination"]: Path(mount["Source"]) for mount in binds}
    mount_policy = (
        mounted == volumes and len(binds) == len(volumes)
        and all(mount["Type"] == "bind" and mount["RW"] is False
                and mount.get("Propagation", "") in ("", "rprivate") for mount in binds)
        and all(path.resolve() == path for path in mounted.values())
    )
    env = dict(item.split("=", 1) for item in config.get("Env") or [] if "=" in item)
    binds_hc = host.get("Binds") or []
    targets = {bind["Target"] for bind in host.get("Mounts") or [] if bind["Type"] != "tmpfs"}
    tmpfs = host.get("Tmpfs") or {}
    tmp_options = set(tmpfs.get("/tmp", "").split(","))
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
    tls_files = root / ".local/tls/server"
    tls_mount_safe = variant != "staging" or service != "web" or (
        tls_files.is_dir() and {item.name for item in tls_files.iterdir()} == {"server.pem", "hsts.conf"}
        and all(item.is_file() and not item.is_symlink() for item in tls_files.iterdir())
    )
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
        "tmpfs": set(tmpfs) == {"/tmp"} and {"rw", "noexec", "nosuid", "mode=1777"} <= tmp_options
            and bool(tmp_options & {"size=16m", "size=16777216"})
            and all(m["Destination"] == "/tmp" for m in container.get("Mounts", []) if m["Type"] == "tmpfs"),
        "sieci i zaufane proxy": proxy_valid and set(settings_net) == expected_networks and (
            settings_net.get(services_net, {}).get("IPAddress") == trusted_proxy
            if service == "web" else env.get("FORWARDED_ALLOW_IPS") == trusted_proxy
            if service == "backend" else True
        ),
        "publikacja portów": published == configured == allowed_ports and not host.get("PublishAllPorts")
            and (valid_web_ports(allowed_ports, variant) if service == "web" else not allowed_ports),
        "wyłącznie dozwolone bindy, bez kodu, docker.sock i CA": mount_policy
            and (not binds_hc or len(binds_hc) == len(volumes))
            and (not targets or targets == set(volumes)) and tls_mount_safe,
        "wyłącznie przypisane sekrety ról": role_token_env(env) == secret_files(volumes),
        "obraz wydania": image_id is None or container.get("Image") == image_id,
    }


def audit(compose, model=None, image_ids=None):
    model = compose.model() if model is None else model
    ids = command(["docker", "ps", "-aq", "--filter",
                   f"label=com.docker.compose.project={compose.project}"], label="Lista kontenerów").split()
    containers = docker_json("inspect", *ids) if ids else []
    by_service = {name: [] for name in SERVICES}
    others = False
    for item in containers:
        service = (item["Config"].get("Labels") or {}).get("com.docker.compose.service")
        if service in by_service:
            by_service[service].append(item)
        else:
            others = True
    network_checks = {"wyłącznie pięć właściwych usług": not others
                      and all(len(matches) == 1 for matches in by_service.values())}
    for name in ("edge", "services"):
        expected_name = model["networks"][name]["name"]
        try:
            networks = docker_json("network", "inspect", expected_name)
        except OpsError:
            networks = []
        net = networks[0] if len(networks) == 1 else {}
        labels = net.get("Labels") or {}
        expected = {item["Id"] for item in (containers if name == "services" else by_service["web"])
                    if item["State"]["Running"]}
        network_checks[f"sieć {name}"] = (
            net.get("Name") == expected_name and labels.get("com.docker.compose.network") == name
            and labels.get("com.docker.compose.project") == compose.project
            and net.get("Driver") == "bridge" and net.get("Internal") is (name == "services")
            and set(net.get("Containers") or {}) == expected
        )
    checks = {"projekt": network_checks}
    for service, matches in by_service.items():
        checks[service] = {"dokładnie jeden kontener": len(matches) == 1}
        if len(matches) == 1:
            checks[service].update(inspect_service(
                matches[0], service, compose.variant, model, compose.project,
                image_id=image_ids[service] if image_ids else None,
            ))
    passed = all(all(results.values()) for results in checks.values())
    for name, results in checks.items():
        for label, ok in results.items():
            print(f"{name}: {'PASS' if ok else 'FAIL'} {label}")
    return {"project": compose.project, "variant": compose.variant, "passed": passed,
            "images": {name: matches[0]["Image"] for name, matches in by_service.items() if len(matches) == 1},
            "at": datetime.now(timezone.utc).isoformat(), "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=VARIANTS, default="staging")
    parser.add_argument("--project")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    env_file = args.env_file or (Path(".env.staging") if args.variant == "staging" else None)
    try:
        project = args.project or ("radh-staging" if args.variant == "staging" else "radh-local")
        report = audit(Compose(args.variant, project, env_file))
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 0 if report["passed"] else 1
    except OpsError as error:
        raise SystemExit(f"FAIL: {error}") from None
    except (OSError, KeyError, TypeError, ValueError):
        raise SystemExit("FAIL: nie można odczytać danych runtime lub zapisać raportu.") from None


if __name__ == "__main__":
    raise SystemExit(main())
