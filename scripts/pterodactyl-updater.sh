#!/usr/bin/env bash
# Safe Pterodactyl maintenance helper for native Panel/Wings installations.
# Panel 1.x -> 2.0 is deliberately NOT automated here; use the official
# side-by-side migration guide and test on an isolated copy first.
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PANEL_DIR="${PANEL_DIR:-/var/www/pterodactyl}"
WINGS_BIN="${WINGS_BIN:-/usr/local/bin/wings}"
WINGS_SERVICE="${WINGS_SERVICE:-wings}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/pterodactyl-updater}"

log() { printf '[pterodactyl-updater] %s\n' "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }
need_root() { [[ "${EUID}" -eq 0 ]] || die "Run as root (sudo)."; }
need_cmd() { command -v "$1" >/dev/null 2>&1 || die "Required command not found: $1"; }

usage() {
  cat <<'EOF'
Usage:
  pterodactyl-updater.sh check
  pterodactyl-updater.sh wings vX.Y.Z --confirm-maintenance
  pterodactyl-updater.sh panel-2x --confirm-panel-2x --backup-confirmed

Commands:
  check       Read-only host, Panel and Wings preflight.
  wings       Safely replace the Wings binary from one exact GitHub release.
              Requires a pinned version, verified SHA-256 digest and explicit maintenance confirmation.
  panel-2x    Run the Panel 2.x built-in updater (php artisan p:upgrade).
              Requires explicit confirmation and a verified backup.

Important:
  - This does not perform a 1.x -> 2.0 migration.
  - Never use panel-2x on a 1.x installation.
  - Test upgrades on an isolated copy before production.
  - Wings is restarted briefly; running game server containers should remain up.
EOF
}

check_panel() {
  log "Panel directory: $PANEL_DIR"
  if [[ -d "$PANEL_DIR" && -f "$PANEL_DIR/artisan" ]]; then
    log "Panel application files found."
    if command -v php >/dev/null 2>&1; then
      php -v | head -n 1
      php -m | grep -qi '^intl$' && log "PHP intl extension: present" || log "WARNING: PHP intl extension is missing."
    else
      log "WARNING: PHP is not installed or not on PATH."
    fi
    if command -v composer >/dev/null 2>&1; then
      composer --version
    else
      log "WARNING: Composer is not installed or not on PATH."
    fi
  else
    log "Panel files not found at the default path (set PANEL_DIR if custom)."
  fi
}

check_wings() {
  if [[ -x "$WINGS_BIN" ]]; then
    log "Wings binary: $WINGS_BIN"
    "$WINGS_BIN" --version 2>&1 | head -n 2 || true
  else
    log "Wings binary not found at $WINGS_BIN."
  fi
  if command -v systemctl >/dev/null 2>&1; then
    systemctl is-active "$WINGS_SERVICE" || true
    systemctl is-enabled "$WINGS_SERVICE" || true
  fi
}

do_check() {
  log "Read-only preflight; no services or files will be changed."
  . /etc/os-release 2>/dev/null || true
  log "OS: ${PRETTY_NAME:-unknown}"
  log "Architecture: $(uname -m)"
  df -h / | tail -n 1
  check_panel
  check_wings
}

update_wings() {
  need_root
  need_cmd curl
  need_cmd file
  need_cmd install
  need_cmd systemctl
  need_cmd python3
  need_cmd docker
  need_cmd timeout

  local requested="${1:-}" arch asset url api_url tmpdir tmp metadata backup stamp confirmation running_containers
  case "$(uname -m)" in
    x86_64|amd64) arch="amd64" ;;
    aarch64|arm64) arch="arm64" ;;
    *) die "Unsupported CPU architecture: $(uname -m). No changes made." ;;
  esac

  [[ "$requested" =~ ^v?[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "An exact Wings version is required (for example v1.13.6); 'latest' is not accepted."
  requested="${requested#v}"
  asset="wings_linux_$arch"
  url="https://github.com/pterodactyl/wings/releases/download/v$requested/$asset"
  api_url="https://api.github.com/repos/pterodactyl/wings/releases/tags/v$requested"

  systemctl is-active --quiet "$WINGS_SERVICE" || die "Wings service is not active. Start/diagnose it before updating."
  [[ -x "$WINGS_BIN" ]] || die "Existing Wings binary not found at $WINGS_BIN."

  tmpdir="$(mktemp -d)"
  trap 'rm -rf "$tmpdir"' EXIT
  tmp="$tmpdir/$asset"
  metadata="$tmpdir/release.json"

  log "Fetching immutable GitHub release metadata for Wings v$requested ($arch)."
  curl --fail --silent --show-error --retry 3 --connect-timeout 15 --max-redirs 0 --proto '=https' --proto-redir '=https' \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" "$api_url" -o "$metadata"
  log "Downloading exact release asset $asset."
  curl --fail --location --silent --show-error --retry 3 --connect-timeout 15 --proto '=https' --proto-redir '=https' "$url" -o "$tmp"
  [[ -s "$tmp" ]] || die "Downloaded file is empty."
  python3 "$SCRIPT_DIR/verify-wings-release.py" --version "$requested" --asset "$asset" --metadata "$metadata" --binary "$tmp" >/dev/null \
    || die "Wings release digest verification failed. No service or installed files were changed."
  file "$tmp" | grep -q 'ELF .* executable' || die "Downloaded asset is not an ELF executable. Existing service is untouched."
  chmod 755 "$tmp"

  # All release provenance and binary checks finish before backup or service changes.
  running_containers="$(timeout 10 docker ps --quiet | wc -l | tr -d '[:space:]')" || die "Could not inspect running Docker containers; no changes made."
  log "Maintenance impact preview: $running_containers Docker containers currently running."
  log "Wings API/control access will be interrupted while the service is stopped. Containers are expected to continue running, but must be checked after maintenance."
  [[ -t 0 ]] || die "An interactive terminal is required to confirm the Wings maintenance window."
  read -r -p "This will briefly stop the Wings API/control service. Type MAINTENANCE to continue: " confirmation </dev/tty
  [[ "$confirmation" == "MAINTENANCE" ]] || die "Maintenance was not confirmed. No service or installed files were changed."

  mkdir -p "$BACKUP_DIR"
  chmod 700 "$BACKUP_DIR"
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  backup="$BACKUP_DIR/wings.$stamp"

  log "Saving current binary to $backup"
  install -m 755 "$WINGS_BIN" "$backup"

  log "Stopping Wings service briefly."
  systemctl stop "$WINGS_SERVICE"
  if ! install -m 755 "$tmp" "$WINGS_BIN.new"; then
    systemctl start "$WINGS_SERVICE" || true
    die "Could not stage new binary; old binary remains in place."
  fi
  mv -f "$WINGS_BIN.new" "$WINGS_BIN"

  log "Starting Wings with the new binary."
  if systemctl start "$WINGS_SERVICE" && systemctl is-active --quiet "$WINGS_SERVICE"; then
    log "Wings update completed. Previous binary retained at $backup"
    "$WINGS_BIN" --version 2>&1 | head -n 2 || true
    return 0
  fi

  log "New Wings binary failed to start; restoring previous binary."
  systemctl stop "$WINGS_SERVICE" || true
  install -m 755 "$backup" "$WINGS_BIN"
  systemctl start "$WINGS_SERVICE" || true
  systemctl is-active --quiet "$WINGS_SERVICE" || die "Rollback binary restored, but Wings still fails to start. Inspect journalctl -u $WINGS_SERVICE."
  die "Update rolled back; previous Wings binary is running."
}

update_panel_2x() {
  need_root
  local confirmed=0 backup_confirmed=0 arg
  for arg in "$@"; do
    case "$arg" in
      --confirm-panel-2x) confirmed=1 ;;
      --backup-confirmed) backup_confirmed=1 ;;
      *) die "Unknown panel-2x option: $arg" ;;
    esac
  done
  [[ "$confirmed" -eq 1 ]] || die "Explicitly pass --confirm-panel-2x only after verifying this installation is already Panel 2.x."
  [[ "$backup_confirmed" -eq 1 ]] || die "Create and verify a database and .env backup, then pass --backup-confirmed."
  [[ -d "$PANEL_DIR" && -f "$PANEL_DIR/artisan" ]] || die "Panel artisan file not found at $PANEL_DIR."
  need_cmd php
  need_cmd composer
  cd "$PANEL_DIR"
  log "Running the official Panel 2.x built-in updater."
  log "This command is ONLY for an installation already on 2.x; it does not migrate 1.x to 2.0."
  php artisan p:upgrade
  log "Panel updater exited successfully. Verify web login, queue worker, cron, nodes and customer workflows."
}

main() {
  local command="${1:-}"
  [[ -n "$command" ]] || { usage; exit 2; }
  shift || true
  case "$command" in
    check) [[ "$#" -eq 0 ]] || die "check takes no options."; do_check ;;
    wings) [[ "$#" -eq 2 && "$2" == "--confirm-maintenance" ]] || die "wings requires an exact version and --confirm-maintenance."; update_wings "$1" ;;
    panel-2x) update_panel_2x "$@" ;;
    -h|--help|help) usage ;;
    *) usage; die "Unknown command: $command" ;;
  esac
}
main "$@"
