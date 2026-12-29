#!/usr/bin/env bash
set -Eeuo pipefail

# Local-checkout bootstrap only. The separately verified archive uses the same
# fixed module list. Pairing remains a separate explicit administrator action.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)"
WORKER_SOURCE="${REPO_ROOT}/orinoco_host_worker"
UNIT_SOURCE="${REPO_ROOT}/deploy/host-worker"
INSTALL_DIR="/opt/orinoco-host-worker"
STATE_DIR="/var/lib/orinoco-host-worker"
SERVICE_USER="orinoco-worker"
SERVICE_GROUP="orinoco-worker"

fail() { printf 'Host worker installer: %s\n' "$1" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || fail "run this installer with sudo/root privileges."
[[ -f /etc/os-release ]] || fail "cannot identify operating system."
# shellcheck disable=SC1091
. /etc/os-release
[[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "24.04" ]] || fail "this bootstrap preview supports Ubuntu 24.04 only."
[[ -d "$WORKER_SOURCE" && -f "$WORKER_SOURCE/worker.py" ]] || fail "worker source is missing; run from a complete repository checkout."
[[ -f "$UNIT_SOURCE/orinoco-host-worker.service" && -f "$UNIT_SOURCE/orinoco-host-worker.timer" ]] || fail "systemd unit files are missing."
command -v python3 >/dev/null 2>&1 || fail "python3 is required."
command -v systemctl >/dev/null 2>&1 || fail "systemd is required."
command -v apt-get >/dev/null 2>&1 || fail "apt-get is required on the supported Ubuntu release."

# Check every existing path component before privileged writes. Checking only
# the final target would miss a symlinked parent such as /opt or /etc/systemd.
for protected_path in \
  /opt \
  "$INSTALL_DIR" \
  "$INSTALL_DIR/venv" \
  "$INSTALL_DIR/orinoco_host_worker" \
  /var \
  /var/lib \
  "$STATE_DIR" \
  /etc \
  /etc/systemd \
  /etc/systemd/system \
  /etc/systemd/system/orinoco-host-worker.service \
  /etc/systemd/system/orinoco-host-worker.timer; do
  [[ ! -L "$protected_path" ]] || fail "refusing symlink at protected path: $protected_path"
done

if ! python3 -c 'import venv' >/dev/null 2>&1; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y python3-venv
fi

if id "$SERVICE_USER" >/dev/null 2>&1; then
  IFS=: read -r _ _ service_uid _ _ service_home service_shell < <(getent passwd "$SERVICE_USER")
  [[ "$service_uid" =~ ^[0-9]+$ && "$service_uid" -lt 1000 ]] || fail "existing worker account is not a system account."
  [[ "$service_home" == "/nonexistent" && "$service_shell" == "/usr/sbin/nologin" ]] || fail "existing worker account has unexpected home or shell settings."
  [[ "$(id -gn "$SERVICE_USER")" == "$SERVICE_GROUP" ]] || fail "existing worker account has an unexpected primary group."
else
  useradd --system --user-group --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin "$SERVICE_USER"
fi

install -d -o root -g root -m 0755 "$INSTALL_DIR"
install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0700 "$STATE_DIR"
install -d -o root -g root -m 0755 "$INSTALL_DIR/orinoco_host_worker"
install -o root -g root -m 0644 "$WORKER_SOURCE/__init__.py" "$INSTALL_DIR/orinoco_host_worker/__init__.py"
install -o root -g root -m 0644 "$WORKER_SOURCE/worker.py" "$INSTALL_DIR/orinoco_host_worker/worker.py"
install -o root -g root -m 0644 "$WORKER_SOURCE/resources.py" "$INSTALL_DIR/orinoco_host_worker/resources.py"
install -o root -g root -m 0644 "$WORKER_SOURCE/identity.py" "$INSTALL_DIR/orinoco_host_worker/identity.py"
install -o root -g root -m 0644 "$WORKER_SOURCE/pairing.py" "$INSTALL_DIR/orinoco_host_worker/pairing.py"
install -o root -g root -m 0644 "$WORKER_SOURCE/heartbeat.py" "$INSTALL_DIR/orinoco_host_worker/heartbeat.py"
install -o root -g root -m 0644 "$WORKER_SOURCE/requirements.lock" "$INSTALL_DIR/orinoco_host_worker/requirements.lock"
python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/python" -m pip install --disable-pip-version-check --no-deps --require-hashes -r "$WORKER_SOURCE/requirements.lock"
install -o root -g root -m 0644 "$UNIT_SOURCE/orinoco-host-worker.service" /etc/systemd/system/orinoco-host-worker.service
install -o root -g root -m 0644 "$UNIT_SOURCE/orinoco-host-worker.timer" /etc/systemd/system/orinoco-host-worker.timer
systemctl daemon-reload
systemctl enable --now orinoco-host-worker.timer
printf 'Host worker bootstrap installed. Local heartbeat timer enabled.\n'
printf 'Pairing is a separate explicit operation using an admin-issued one-time token.\n'
printf 'The worker sends only bounded read-only heartbeat evidence; no remote repair actions are available.\n'
