#!/usr/bin/env bash
set -Eeuo pipefail

fail() { printf 'Orinoco Host Worker signer installer: %s\n' "$1" >&2; exit 1; }
[[ "$(id -u)" -eq 0 ]] || fail "run this installer with sudo/root after verifying the signed release archive."
[[ "$#" -eq 2 ]] || fail "usage: install-host-worker-signer.sh APP_UID APP_GID"
readonly APP_UID="$1"
readonly APP_GID="$2"
[[ "$APP_UID" =~ ^[1-9][0-9]{0,8}$ ]] || fail "APP_UID must be a positive numeric UID."
[[ "$APP_GID" =~ ^[1-9][0-9]{0,8}$ ]] || fail "APP_GID must be a positive numeric GID."
[[ -f /etc/os-release ]] || fail "cannot identify this operating system."
# shellcheck disable=SC1091
. /etc/os-release
[[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "24.04" ]] || fail "only Ubuntu 24.04 is supported."
[[ "$(uname -m)" == "x86_64" ]] || fail "only x86_64 is supported."
for tool in python3.12 systemctl getent groupadd useradd install; do command -v "$tool" >/dev/null 2>&1 || fail "required tool missing: $tool"; done

readonly SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
shopt -s nullglob
wheels=("$SOURCE_DIR"/orinoco_host_worker_signer-0.1.0-py3-none-any.whl)
[[ "${#wheels[@]}" -eq 1 ]] || fail "expected exactly one version-pinned signer wheel."
[[ -f "$SOURCE_DIR/requirements.lock" ]] || fail "hash-locked signer dependencies are missing."
[[ -f "$SOURCE_DIR/orinoco-host-worker-signer.service" ]] || fail "signer systemd unit is missing."
[[ -f "$SOURCE_DIR/orinoco-host-worker-signer.conf.example" ]] || fail "signer configuration template is missing."

if getent group orinoco-host-worker >/dev/null 2>&1; then
  existing_gid="$(getent group orinoco-host-worker | cut -d: -f3)"
  [[ "$existing_gid" == "$APP_GID" ]] || fail "orinoco-host-worker group exists with a different GID."
else
  groupadd --system --gid "$APP_GID" orinoco-host-worker
fi

if id orinoco-worker-signer >/dev/null 2>&1; then
  [[ "$(id -g orinoco-worker-signer)" == "$APP_GID" ]] || fail "existing signer account has a different primary group."
else
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --gid orinoco-host-worker orinoco-worker-signer
fi

readonly INSTALL_DIR="/opt/orinoco-host-worker-signer"
readonly STATE_DIR="/var/lib/orinoco-host-worker-signer"
readonly LOG_DIR="/var/log/orinoco-host-worker-signer"
readonly PUBLIC_CRL_DIR="/var/lib/orinoco-host-worker-signer-public"
readonly CONFIG_FILE="/etc/orinoco-host-worker-signer.conf"
[[ ! -e "$INSTALL_DIR" && ! -L "$INSTALL_DIR" ]] || fail "signer install directory already exists; use a reviewed upgrade procedure."
[[ ! -e "$STATE_DIR" && ! -L "$STATE_DIR" ]] || fail "signer state already exists; refusing to overwrite or replace it."
[[ ! -e "$CONFIG_FILE" && ! -L "$CONFIG_FILE" ]] || fail "signer configuration already exists; inspect it before upgrading."
[[ ! -e "$PUBLIC_CRL_DIR" && ! -L "$PUBLIC_CRL_DIR" ]] || fail "public CRL directory already exists; inspect it before installing."

install -d -o root -g root -m 0755 "$INSTALL_DIR"
python3.12 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/python" -m pip install --disable-pip-version-check --no-cache-dir --require-hashes -r "$SOURCE_DIR/requirements.lock"
"$INSTALL_DIR/venv/bin/python" -m pip install --disable-pip-version-check --no-cache-dir --no-deps "${wheels[0]}"
install -d -o orinoco-worker-signer -g orinoco-worker-signer -m 0700 "$STATE_DIR"
install -d -o orinoco-worker-signer -g orinoco-worker-signer -m 0700 "$LOG_DIR"
install -d -o orinoco-worker-signer -g orinoco-host-worker -m 0750 "$PUBLIC_CRL_DIR"
install -o root -g root -m 0644 "$SOURCE_DIR/orinoco-host-worker-signer.service" /etc/systemd/system/orinoco-host-worker-signer.service
printf 'ORINOCO_APP_UID=%s\n' "$APP_UID" > "$CONFIG_FILE"
chown root:root "$CONFIG_FILE"
chmod 0640 "$CONFIG_FILE"
chown -R root:root "$INSTALL_DIR"
chmod -R go-w "$INSTALL_DIR"

systemctl daemon-reload
systemctl enable orinoco-host-worker-signer.service

printf '\nSigner package installed and service enabled (not started).\n'
printf 'Next: follow the offline-root provisioning runbook. The service will fail closed until the intermediate key, intermediate certificate and public root certificate are provisioned.\n'
printf 'The Orinoco app must be able to connect to /run/orinoco-host-worker-signer/signer.sock using UID %s and GID %s.\n' "$APP_UID" "$APP_GID"
printf 'If Orinoco runs in a container, mount only the socket directory into the container and verify host-visible SO_PEERCRED UID/GID before enabling pairing.\n'
