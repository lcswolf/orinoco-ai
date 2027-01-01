#!/usr/bin/env bash
set -Eeuo pipefail

INSTALL_DIR="/opt/orinoco-host-worker"
STATE_DIR="/var/lib/orinoco-host-worker"
SERVICE_USER="orinoco-worker"
SERVICE_GROUP="orinoco-worker"

fail() { printf 'Host worker uninstaller: %s\n' "$1" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || fail "run this uninstaller with sudo/root privileges."
[[ "${1:-}" == "" || "${1:-}" == "--purge-state" ]] || fail "usage: sudo bash scripts/uninstall-host-worker.sh [--purge-state]"

# Never let cleanup follow a symlink into an unrelated location.
for protected_path in \
  /opt \
  "$INSTALL_DIR" \
  /var \
  /var/lib \
  "$STATE_DIR" \
  "$STATE_DIR/heartbeat.json" \
  "$STATE_DIR/pairing" \
  "$STATE_DIR/worker-identity-ed25519.pem" \
  /etc \
  /etc/systemd \
  /etc/systemd/system \
  /etc/systemd/system/orinoco-host-worker.service \
  /etc/systemd/system/orinoco-host-worker.timer; do
  [[ ! -L "$protected_path" ]] || fail "refusing symlink at protected path: $protected_path"
done

if id "$SERVICE_USER" >/dev/null 2>&1; then
  IFS=: read -r _ _ service_uid _ _ service_home service_shell < <(getent passwd "$SERVICE_USER")
  [[ "$service_uid" =~ ^[0-9]+$ && "$service_uid" -lt 1000 ]] || fail "existing worker account is not a system account."
  [[ "$service_home" == "/nonexistent" && "$service_shell" == "/usr/sbin/nologin" ]] || fail "existing worker account has unexpected home or shell settings."
  [[ "$(id -gn "$SERVICE_USER")" == "$SERVICE_GROUP" ]] || fail "existing worker account has an unexpected primary group."
fi

# Preserve the unprivileged service account when it owns a prepared or paired
# identity. Removing that account would orphan the private key and make a
# safe reinstall impossible. A deliberate purge removes both state and account.
has_identity_state=false
if [[ -d "$STATE_DIR/pairing" || -f "$STATE_DIR/worker-identity-ed25519.pem" ]]; then
  has_identity_state=true
fi

systemctl disable --now orinoco-host-worker.timer >/dev/null 2>&1 || true
systemctl stop orinoco-host-worker.service >/dev/null 2>&1 || true
rm -f /etc/systemd/system/orinoco-host-worker.service /etc/systemd/system/orinoco-host-worker.timer
systemctl daemon-reload
rm -rf -- "$INSTALL_DIR"

if [[ "${1:-}" == "--purge-state" ]]; then
  rm -rf -- "$STATE_DIR"
elif [[ -d "$STATE_DIR" ]]; then
  if [[ -f "$STATE_DIR/heartbeat.json" ]]; then
    chown root:root "$STATE_DIR/heartbeat.json"
    chmod 0600 "$STATE_DIR/heartbeat.json"
  fi
  chown root:root "$STATE_DIR"
  chmod 0700 "$STATE_DIR"
fi

if id "$SERVICE_USER" >/dev/null 2>&1; then
  if [[ "${1:-}" == "--purge-state" || "$has_identity_state" != true ]]; then
    userdel "$SERVICE_USER"
  else
    printf 'Preserving locked service account %s because it owns the retained Host Worker identity.\\n' "$SERVICE_USER"
  fi
fi

if [[ "${1:-}" == "--purge-state" ]]; then
  printf 'Host worker removed; private state was explicitly purged.\n'
else
  printf 'Host worker removed; private heartbeat state was preserved at %s.\n' "$STATE_DIR"
fi
