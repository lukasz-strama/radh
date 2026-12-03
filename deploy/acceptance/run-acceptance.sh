#!/usr/bin/env bash
set +x
set -Eeuo pipefail
umask 077

usage() {
  printf '%s\n' 'Użycie w checkout na VM: run-acceptance.sh ETAP ARGUMENTY' \
    'all WERSJA_A WERSJA_B [--resume] | preflight | deploy WERSJA [--setup-host|--resume]' \
    'prepare-b A B | rollback A B' \
    'rotation WERSJA | monitoring WERSJA [--faults] | scan WERSJA | collect'
}

stage=${1:-}
if [[ "$stage" == "--help" || -z "$stage" ]]; then usage; exit 0; fi
shift
root=$(git rev-parse --show-toplevel)
cd "$root"
root=$(pwd -P)
evidence_id=${RADH_EVIDENCE:-$(date -u +%Y%m%d)}
[[ "$evidence_id" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$ ]] || exit 2
out="$root/.local/evidence/$evidence_id"
if [[ "$stage" != preflight ]]; then
  mkdir -p -- "$out"
  [[ "$(realpath -- "$out")" == "$out" ]] || exit 2
  chmod 0700 "$out"
fi
envfile=.env.staging
ca=.local/tls/ca.crt
store=.local/releases
compose=(docker compose --env-file "$envfile" -p radh-staging -f compose.yaml -f compose.staging.yaml -f compose.monitoring.yaml)
release=(python3 -m deploy.release --monitoring --ca-file "$ca")
probes=(python3 -m deploy.acceptance.probes)

say() { printf '%s\n' "$*"; }
die() { say "FAIL: $*" >&2; exit 1; }
as_root() { [[ $EUID -eq 0 ]] || die 'Uruchom etap jako root na dedykowanej VM.'; }
confirm() {
  local answer
  if [[ "${approved:-no}" == yes ]]; then return; fi
  say "$1"
  read -r -p 'Wpisz TAK, aby wykonać operację: ' answer
  [[ "$answer" == TAK ]] || die 'Brak potwierdzenia operatora.'
}
version_arg() { [[ "${1:-}" =~ ^[a-z0-9][a-z0-9._-]{0,63}$ ]] || die 'Podaj poprawny identyfikator wersji.'; }

preflight() {
  local failed=0 tool file
  say "Git SHA $(git rev-parse HEAD)"
  python3 --version || failed=1
  for tool in docker curl openssl systemctl nft; do
    command -v "$tool" >/dev/null || { say "FAIL brak $tool"; failed=1; }
  done
  docker version --format '{{.Server.Version}}' || failed=1
  docker compose version || failed=1
  "${compose[@]}" config --quiet || failed=1
  nft list table inet radh_staging >/dev/null || { say 'FAIL firewall stagingu'; failed=1; }
  for file in "$envfile" "$ca" .local/tls/server/server.pem; do
    [[ -f "$file" ]] || { say "FAIL brak $file"; failed=1; }
  done
  python3 deploy/staging_tls.py check || failed=1
  for file in alice bob mallory alice.previous bob.previous mallory.previous; do
    if [[ -f ".local/secrets/$file" ]]; then
      [[ ! -L ".local/secrets/$file" && $(stat -c '%u:%g:%a:%h' ".local/secrets/$file") == 10001:10001:400:1 ]] ||
        { say "FAIL metadane poświadczenia $file"; failed=1; }
    else
      say "NOT RUN poświadczenie $file, do przygotowania przez init_secrets.py."
    fi
  done
  systemctl is-active radh-monitoring-metrics.timer || say 'NOT RUN timer kolektora, wymaga konfiguracji.'
  command -v trivy >/dev/null || say 'NOT RUN Trivy, patrz instrukcja w deploy/acceptance/README.md.'
  "${compose[@]}" config --images | sort -u | while IFS= read -r file; do
    docker image inspect --format 'PASS lokalny obraz {{.Id}}' "$file" 2>/dev/null ||
      say "NOT RUN obraz jeszcze nieprzygotowany lokalnie: $file"
  done
  df -h "$root" /var/lib
  free -h
  nproc
  (( failed == 0 )) || die 'Usuń zgłoszone blokery preflight.'
  say 'PASS preflight modelu i hosta.'
}

setup_host() {
  install -d -o root -g 10001 -m 2750 /var/lib/radh-monitoring
  chmod 2750 /var/lib/radh-monitoring
  if [[ -f /sys/fs/selinux/enforce ]]; then
    chcon --type=container_file_t --range=s0 /var/lib/radh-monitoring
    if [[ -f /var/lib/radh-monitoring/metrics.prom ]]; then
      chcon --type=container_file_t --range=s0 /var/lib/radh-monitoring/metrics.prom
    fi
  fi
  install -d -o root -g systemd-journal -m 2755 /var/log/journal
  install -D -o root -g root -m 0644 deploy/journald-radh.conf /etc/systemd/journald.conf.d/radh-retention.conf
  install -o root -g root -m 0644 deploy/systemd/radh-monitoring-metrics.{service,timer} /etc/systemd/system/
  if [[ "$root" != /opt/radh ]]; then
    [[ "$root" =~ ^/[a-zA-Z0-9/_.-]+$ ]] || die 'Ścieżka checkout nie nadaje się do automatycznej konfiguracji jednostki.'
    install -d -m 0755 /opt/radh /etc/systemd/system/radh-monitoring-metrics.service.d
    printf '[Service]\nBindReadOnlyPaths=%s:/opt/radh\n' "$root" > /etc/systemd/system/radh-monitoring-metrics.service.d/radh-checkout.conf
  fi
  systemctl daemon-reload
  systemctl restart systemd-journald
  systemctl enable --now radh-monitoring-metrics.timer
}
deploy() {
  local version=$1
  preflight
  if [[ "${2:-}" == --resume ]]; then
    "${release[@]}" verify "$version"
    save_verification "$version" "$version-deploy"
    return
  fi
  if [[ "${2:-}" == --setup-host ]]; then
    confirm 'Zmiana konfiguracji systemd i journald na tej VM oraz uruchomienie kolektora.'
    setup_host
  fi
  systemctl is-active --quiet radh-monitoring-metrics.timer || die 'Najpierw skonfiguruj timer kolektora lub użyj --setup-host.'
  python3 deploy/init_secrets.py
  if ! systemctl start radh-monitoring-metrics.service; then
    systemctl show radh-monitoring-metrics.service -p Result -p ExecMainStatus
    journalctl -u radh-monitoring-metrics.service --since '-1 min' --no-pager -o cat |
      grep '^FAIL: kolektor metryk:' | tail -3 || true
    die 'Usługa kolektora nie zapisała snapshotu. Sprawdź bieżący status powyżej.'
  fi
  local snapshot=/var/lib/radh-monitoring/metrics.prom
  [[ -f "$snapshot" ]] && (( $(date +%s) - $(stat -c %Y "$snapshot") < 60 )) ||
    die 'Usługa kolektora nie zapisała świeżego snapshotu.'
  say 'PASS świeży snapshot z systemd.'
  if [[ ! -f "$store/$version.json" ]]; then "${release[@]}" build "$version"; fi
  "${release[@]}" deploy "$version"
  save_verification "$version" "$version-deploy"
}
save_verification() {
  cp -- "$store/$1.json" "$out/$2-manifest.json"
  cp -- "$store/$1.verified.json" "$out/$2-runtime.json"
}

prepare_b() {
  local a=$1 b=$2 original branch revision
  [[ -f "$store/$a.json" && -f "$store/$a.verified.json" ]] ||
    die "Wersja A ($a) wymaga udanego deploy i zapisanego potwierdzenia."
  [[ "$a" != "$b" && ! -e "$store/$b.json" ]] || die 'Wybierz nową wersję B.'
  [[ -z "$(git status --porcelain)" ]] || die 'Checkout musi być czysty.'
  original=$(git rev-parse HEAD)
  revision=$(python3 - "$a" <<'PY'
import sys
from deploy.release import load_manifest, OpsError
try:
    print(load_manifest(sys.argv[1], monitoring=True, verified=True)["git_sha"])
except (OpsError, OSError, KeyError, TypeError, ValueError):
    raise SystemExit("FAIL: nie można zweryfikować manifestu wydania A.") from None
PY
  )
  git merge-base --is-ancestor "$revision" "$original" ||
    die 'Checkout musi wskazywać SHA wersji A lub jego potomka.'
  branch="qa/120-rollback-$b"
  for file in backend/radh-staging-rollback-probe.txt frontend/public/radh-staging-rollback-probe.txt; do
    [[ ! -e "$file" ]] || die 'Znacznik próby już istnieje w checkout.'
  done
  git switch -c "$branch"
  printf '%s\n' "$b" | tee backend/radh-staging-rollback-probe.txt > frontend/public/radh-staging-rollback-probe.txt
  git add -- backend/radh-staging-rollback-probe.txt frontend/public/radh-staging-rollback-probe.txt
  git -c user.name='RADH QA VM' -c user.email='radh-qa@localhost' commit -m 'test(deploy): oznacz obrazy kontrolnej wersji stagingu'
  if ! "${release[@]}" build "$b"; then
    git switch --detach "$original"
    die 'Budowa B nie przeszła.'
  fi
  git switch --detach "$original"
}

private_state() {
  local file
  for file in .local/secrets/{alice,bob,mallory}{,.previous} "$ca" .local/tls/server/{server.pem,hsts.conf} /etc/radh-staging.nft; do
    stat -c '%d:%i:%u:%g:%a' -- "$file"
    sha256sum -- "$file"
  done
}
rollback() {
  local a=$1 b=$2 before sampled volume volume_name
  confirm 'Próba A → B → A odtworzy kontenery i zakończy aktywne sesje.'
  python3 - "$a" "$b" <<'PY'
import sys
from deploy.release import load_manifest, check_images, inspect_image, require
a, b = [load_manifest(name, monitoring=True) for name in sys.argv[1:]]
for manifest in (a, b):
    check_images(manifest)
require(a["git_sha"] != b["git_sha"], "Zestawy muszą pochodzić z odrębnych commitów.")
require(a["monitoring_config"] == b["monitoring_config"] and a["compose_sha256"] == b["compose_sha256"],
        "Wersje A i B wymagają zgodnego modelu oraz konfiguracji monitoringu.")
require(any(inspect_image(a["images"][kind]["reference"])["RootFS"]["Layers"] !=
            inspect_image(b["images"][kind]["reference"])["RootFS"]["Layers"]
            for kind in ("runtime", "web")), "Warstwy aplikacji A i B są identyczne.")
print("PASS odrębne zestawy obrazów aplikacji.")
PY
  before=$(private_state)
  "${release[@]}" deploy "$a"
  save_verification "$a" "01-$a"
  volume_name=$(python3 -c 'from deploy.verify_runtime import PROMETHEUS_VOLUME; print("radh-staging_" + PROMETHEUS_VOLUME)')
  volume=$(docker volume inspect "$volume_name" --format '{{.CreatedAt}} {{.Mountpoint}}')
  sampled=$(date +%s)
  "${probes[@]}" history "$a" --at "$sampled"
  "${release[@]}" deploy "$b"
  save_verification "$b" "02-$b"
  "${probes[@]}" history "$b" --at "$sampled"
  "${release[@]}" rollback "$a"
  save_verification "$a" "03-$a"
  "${probes[@]}" history "$a" --at "$sampled"
  [[ "$before" == "$(private_state)" ]] || die 'Zmieniono sekret, TLS albo firewall.'
  [[ "$volume" == "$(docker volume inspect "$volume_name" --format '{{.CreatedAt}} {{.Mountpoint}}')" ]] ||
    die 'Zmieniono wolumen Prometheusa.'
  python3 - "$out/02-$b-runtime.json" "$out/03-$a-runtime.json" <<'PY'
import sys
from pathlib import Path
from deploy.release import read_json, require
require(all(read_json(Path(path))["session_reset"] == "PASS" for path in sys.argv[1:]),
        "Brak dowodu odrzucenia poprzednich poświadczeń sesji.")
PY
  say 'PASS rollback: ID, healthcheck, smoke, monitoring, historia metryk, poświadczenia i TLS.'
  say 'NOT RUN interfejs przeglądarki: podczas osobnej próby sprawdź komunikat przy otwartej sesji.'
}

scan() {
  local version=$1 cache="$out/.trivy-cache" image id total state=0
  if ! command -v trivy >/dev/null; then
    say 'NOT RUN brak Trivy. Instrukcja instalacji: deploy/acceptance/README.md.'
    return 3
  fi
  python3 - "$version" > "$out/scan-subjects.tsv" <<'PY'
import sys
from deploy.release import load_manifest, check_images
m = load_manifest(sys.argv[1], monitoring=True, verified=True)
check_images(m)
for kind, record in m["images"].items():
    print(kind, record["id"], m["git_sha"], record.get("source", "-"), sep="\t")
PY
  trivy image --cache-dir "$cache" --download-db-only
  trivy --cache-dir "$cache" --version > "$out/trivy-version.txt"
  python3 - "$cache/db/metadata.json" "$out/trivy-db.json" <<'PY'
from datetime import datetime, timezone
from pathlib import Path
import sys
from deploy.release import read_json, write_json, require
db = read_json(Path(sys.argv[1]))
require(datetime.fromisoformat(db["NextUpdate"].replace("Z", "+00:00")) > datetime.now(timezone.utc),
        "Baza podatności jest przeterminowana.")
write_json(Path(sys.argv[2]), {key: db[key] for key in ("Version", "UpdatedAt", "NextUpdate", "DownloadedAt")})
PY
  while IFS=$'\t' read -r image id _; do
    trivy image --cache-dir "$cache" --image-src docker --skip-db-update --format cyclonedx \
      --output "$out/$image-sbom.json" "$id" || { say "FAIL $image SBOM"; state=1; }
    if trivy image --cache-dir "$cache" --image-src docker --skip-db-update --ignorefile /dev/null \
      --scanners vuln --severity HIGH,CRITICAL --format json --output "$out/$image-cve.json" "$id"; then
      total=$(python3 -c 'import json,sys; print(sum(len(item.get("Vulnerabilities") or []) for item in json.load(open(sys.argv[1])).get("Results", [])))' "$out/$image-cve.json")
      say "$image HIGH/CRITICAL: $total ($id)"
      if (( total > 0 )); then state=1; fi
    else
      say "FAIL $image skan CVE"; state=1
    fi
  done < "$out/scan-subjects.tsv"
  if (( state != 0 )); then die 'Co najmniej jeden błąd lub wynik HIGH/CRITICAL. Przekaż raport do triage.'; fi
}
collect() {
  local name report="$out/summary.md" entry
  {
    printf '# RADH staging — materiał QA\n\n- Data UTC: %s\n- Git SHA checkoutu: %s\n' "$(date -u +%FT%TZ)" "$(git rev-parse HEAD)"
    printf -- '- Docker Engine: %s\n- Compose: %s\n\n' "$(docker version --format '{{.Server.Version}}')" "$(docker compose version --short)"
    "${compose[@]}" ps --format '{{.Service}} {{.State}} {{.Health}}'
    printf '\n| Etap | Wynik |\n| --- | --- |\n'
    for name in deploy prepare-b rollback rotation monitoring scan; do
      if [[ -f "$out/$name.status" ]]; then entry=$(<"$out/$name.status"); else entry='NOT RUN'; fi
      printf '| %s | %s |\n' "$name" "$entry"
    done
    printf '\nOdbiór alarmów, przeglądarki i triage pozostaje po stronie QA.\n'
  } > "$report"
  local -a members=(summary.md)
  local candidate
  for candidate in "$out"/*; do
    [[ -f "$candidate" && ! -L "$candidate" ]] || continue
    name=${candidate##*/}
    case "$name" in
      deploy.log|prepare-b.log|rollback.log|rotation.log|monitoring.log|scan.log|*.status|*-manifest.json|*-runtime.json|*-sbom.json|*-cve.json|trivy-db.json|trivy-version.txt|scan-subjects.tsv)
        members+=("$name");;
    esac
  done
  tar -C "$out" -czf "$out/qa-evidence.tar.gz" -- "${members[@]}"
  say "PASS materiały: $report i $out/qa-evidence.tar.gz"
}
run_stage() {
  case "$stage" in
    deploy) as_root; version_arg "${1:-}"; deploy "$@";;
    prepare-b) as_root; version_arg "${1:-}"; version_arg "${2:-}"; prepare_b "$@";;
    rollback) as_root; version_arg "${1:-}"; version_arg "${2:-}"; rollback "$@";;
    rotation)
      as_root; version_arg "${1:-}"; confirm 'Próba trwale zmieni poświadczenia wszystkich trzech ról.'
      timeout 850 "${probes[@]}" rotation "$1";;
    monitoring)
      as_root; version_arg "${1:-}"
      if [[ "${2:-}" == --faults ]]; then
        confirm 'Kontrolowana przerwa Alice, canary 5xx i chwilowy snapshot krótkiego certyfikatu.'
        timeout 850 "${probes[@]}" monitoring "$1" --faults
      else
        timeout 130 "${probes[@]}" monitoring "$1"
      fi;;
    scan) as_root; version_arg "${1:-}"; scan "$1";;
    *) usage; return 2;;
  esac
}
log_stage() (
    local stage=$1
    shift
    printf 'FAIL lub przerwano\n' > "$out/$stage.status"
    # Podpowłoka zachowuje errexit i pozwala zapisać osobny status po zakończeniu.
    set +e
    (set -e; run_stage "$@") 2>&1 | tee "$out/$stage.log"
    results=("${PIPESTATUS[@]}")
    if (( results[0] == 3 )); then printf 'NOT RUN\n' > "$out/$stage.status"
    elif (( results[0] == 0 && results[1] == 0 )); then printf 'PASS\n' > "$out/$stage.status"
    fi
    say "Dowody: $out"
    (( results[0] == 0 )) || exit "${results[0]}"
    exit "${results[1]}"
)

all_stages() {
  local a=$1 b=$2 approved=no
  as_root
  version_arg "$a"
  version_arg "$b"
  [[ "$a" != "$b" ]] || die 'Wybierz dwie odrębne wersje.'
  confirm 'Pełny odbiór odtworzy staging, zakończy sesje, może skonfigurować journald i kolektor, zrotuje tokeny oraz sprawdzi kontrolowane alarmy.'
  approved=yes
  trap 'status=$?; trap - EXIT; set +e; (set -e; collect); exit "$status"' EXIT
  if [[ "${3:-}" == --resume ]]; then
    log_stage deploy "$a" --resume
  elif systemctl is-active --quiet radh-monitoring-metrics.timer &&
    cmp -s deploy/systemd/radh-monitoring-metrics.service /etc/systemd/system/radh-monitoring-metrics.service &&
    [[ $(stat -c '%u:%g:%a' /var/lib/radh-monitoring 2>/dev/null) == 0:10001:2750 ]]; then
    log_stage deploy "$a"
  else
    log_stage deploy "$a" --setup-host
  fi
  log_stage prepare-b "$a" "$b"
  log_stage rollback "$a" "$b"
  log_stage rotation "$a"
  log_stage monitoring "$a" --faults
  log_stage scan "$a"
}

case "$stage" in
  preflight) as_root; preflight;;
  collect) as_root; collect;;
  all) [[ $# == 2 || ( $# == 3 && $3 == --resume ) ]] || { usage; exit 2; }; all_stages "$@";;
  deploy|prepare-b|rollback|rotation|monitoring|scan) log_stage "$stage" "$@";;
  *) usage; exit 2;;
esac
