#!/usr/bin/env bash
set -Eeuo pipefail

fail() { printf 'Legacy Host Worker CA retirement: %s\n' "$1" >&2; exit 1; }
[[ "$(id -u)" -eq 0 ]] || fail "run this script with sudo/root on the Orinoco host."
[[ "$#" -eq 2 && "$2" == "--confirm-orinoco-stopped" ]] || fail "usage: retire-legacy-host-worker-ca.sh ORINOCO_DATA_DIRECTORY --confirm-orinoco-stopped"
readonly DATA_DIR="$1"
[[ "$DATA_DIR" == /* ]] || fail "data directory must be an absolute host path."
[[ -d "$DATA_DIR" && ! -L "$DATA_DIR" ]] || fail "data directory must be an existing real directory, not a symlink."
readonly LEGACY_DIR="$DATA_DIR/host-worker-ca"
readonly LEGACY_KEY="$LEGACY_DIR/host-worker-ca-key.pem"
readonly LEGACY_CERT="$LEGACY_DIR/host-worker-ca-cert.pem"
[[ -d "$LEGACY_DIR" && ! -L "$LEGACY_DIR" ]] || {
  printf 'No legacy Host Worker CA directory found; nothing to retire.\n'
  exit 0
}
if [[ ! -e "$LEGACY_KEY" && ! -L "$LEGACY_KEY" ]]; then
  printf 'No legacy Host Worker CA private key found; nothing to retire.\n'
  exit 0
fi
[[ -f "$LEGACY_KEY" && ! -L "$LEGACY_KEY" ]] || fail "legacy private key is not a regular file; inspect manually and do not follow symlinks."

readonly ARCHIVE_DIR="/root/orinoco-legacy-host-worker-ca-$(date -u +%Y%m%dT%H%M%SZ)"
install -d -o root -g root -m 0700 "$ARCHIVE_DIR"
mv -- "$LEGACY_KEY" "$ARCHIVE_DIR/host-worker-ca-key.pem"
if [[ -f "$LEGACY_CERT" && ! -L "$LEGACY_CERT" ]]; then
  mv -- "$LEGACY_CERT" "$ARCHIVE_DIR/host-worker-ca-cert.pem"
fi
chown root:root "$ARCHIVE_DIR/host-worker-ca-key.pem"
chmod 0600 "$ARCHIVE_DIR/host-worker-ca-key.pem"
if [[ -f "$ARCHIVE_DIR/host-worker-ca-cert.pem" ]]; then
  chown root:root "$ARCHIVE_DIR/host-worker-ca-cert.pem"
  chmod 0644 "$ARCHIVE_DIR/host-worker-ca-cert.pem"
fi
printf 'Legacy CA private key moved to %s and is no longer readable by the Orinoco service account.\n' "$ARCHIVE_DIR"
printf 'Do not copy this key into the isolated signer. Existing workers paired to the legacy root must be revoked and explicitly re-paired under the new offline root before production use.\n'
