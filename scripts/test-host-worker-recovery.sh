#!/usr/bin/env bash
set -Eeuo pipefail

INSTALL_DIR="/opt/orinoco-host-worker"
STATE_DIR="/var/lib/orinoco-host-worker"
WORKER_FILE="$INSTALL_DIR/orinoco_host_worker/worker.py"
TIMER_UNIT="orinoco-host-worker.timer"
SERVICE_UNIT="orinoco-host-worker.service"

fail() { printf 'Host worker recovery test: %s\n' "$1" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || fail "run this test with sudo/root privileges."
[[ -f "$WORKER_FILE" && ! -L "$WORKER_FILE" ]] || fail "installed worker file is missing or is a symlink."
[[ -d "$STATE_DIR" && ! -L "$STATE_DIR" ]] || fail "worker state directory is missing or is a symlink."
[[ -f "$STATE_DIR/heartbeat.json" && ! -L "$STATE_DIR/heartbeat.json" ]] || fail "current heartbeat is missing or is a symlink."
[[ "$(stat -c '%U:%G' "$WORKER_FILE")" == "root:root" ]] || fail "installed worker file must be root-owned."
command -v systemctl >/dev/null 2>&1 || fail "systemd is required."
systemctl cat "$SERVICE_UNIT" >/dev/null 2>&1 || fail "worker service unit is not installed."
systemctl cat "$TIMER_UNIT" >/dev/null 2>&1 || fail "worker timer unit is not installed."
systemctl is-active --quiet "$SERVICE_UNIT" && fail "worker service is already active; retry when it is idle." || true

timer_was_active=false
timer_was_enabled=false
systemctl is-active --quiet "$TIMER_UNIT" && timer_was_active=true || true
systemctl is-enabled --quiet "$TIMER_UNIT" && timer_was_enabled=true || true

test_dir="$(mktemp -d /run/orinoco-host-worker-recovery.XXXXXX)"
backup_file="$test_dir/worker.py"
cp --preserve=mode,ownership,timestamps -- "$WORKER_FILE" "$backup_file"

cleanup() {
  local exit_status=$?
  local cleanup_failed=false
  trap - EXIT

  if [[ -f "$backup_file" ]]; then
    cp --preserve=mode,ownership,timestamps -- "$backup_file" "$WORKER_FILE" || cleanup_failed=true
    chown root:root "$WORKER_FILE" 2>/dev/null || cleanup_failed=true
    chmod 0644 "$WORKER_FILE" 2>/dev/null || cleanup_failed=true
    systemctl reset-failed "$SERVICE_UNIT" >/dev/null 2>&1 || true
    systemctl start "$SERVICE_UNIT" >/dev/null 2>&1 || cleanup_failed=true
    [[ "$(systemctl show "$SERVICE_UNIT" --property=Result --value 2>/dev/null || true)" == "success" ]] || cleanup_failed=true
  fi

  if [[ "$timer_was_active" == true ]]; then
    systemctl start "$TIMER_UNIT" >/dev/null 2>&1 || cleanup_failed=true
  else
    systemctl stop "$TIMER_UNIT" >/dev/null 2>&1 || cleanup_failed=true
  fi
  if [[ "$timer_was_enabled" == true ]]; then
    systemctl enable "$TIMER_UNIT" >/dev/null 2>&1 || cleanup_failed=true
  else
    systemctl disable "$TIMER_UNIT" >/dev/null 2>&1 || cleanup_failed=true
  fi

  rm -rf -- "$test_dir"
  if [[ "$cleanup_failed" == true && "$exit_status" -eq 0 ]]; then
    printf 'Host worker recovery test: cleanup could not fully restore the original service/timer state.\n' >&2
    exit_status=1
  fi
  exit "$exit_status"
}
trap cleanup EXIT

before="$(stat -c '%Y' "$STATE_DIR/heartbeat.json" 2>/dev/null || printf '0')"
[[ "$before" =~ ^[0-9]+$ ]] || fail "could not read the current heartbeat timestamp."

systemctl stop "$TIMER_UNIT"
printf 'raise SystemExit(23)\n' > "$WORKER_FILE"
chown root:root "$WORKER_FILE"
chmod 0644 "$WORKER_FILE"

if systemctl start "$SERVICE_UNIT"; then
  fail "the deliberately failing worker unexpectedly succeeded."
fi
failure_result="$(systemctl show "$SERVICE_UNIT" --property=Result --value)"
[[ "$failure_result" == "exit-code" ]] || fail "systemd did not record the expected exit-code failure (got: $failure_result)."
printf 'PASS: systemd detected the deliberate worker failure.\n'

cp --preserve=mode,ownership,timestamps -- "$backup_file" "$WORKER_FILE"
systemctl reset-failed "$SERVICE_UNIT"
sleep 1
systemctl start "$SERVICE_UNIT"
recovery_result="$(systemctl show "$SERVICE_UNIT" --property=Result --value)"
[[ "$recovery_result" == "success" ]] || fail "worker did not recover successfully (got: $recovery_result)."
after="$(stat -c '%Y' "$STATE_DIR/heartbeat.json")"
[[ "$after" =~ ^[0-9]+$ && "$after" -gt "$before" ]] || fail "recovery did not produce a newer heartbeat."
printf 'PASS: original worker recovered and heartbeat advanced (%s -> %s).\n' "$before" "$after"
printf 'The original worker and prior timer state will now be restored automatically.\n'
