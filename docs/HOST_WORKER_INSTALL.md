# Host Worker Ubuntu 24.04 Install and Acceptance Runbook

**Status:** Preview acceptance procedure for PR #468. Use only a disposable Ubuntu 24.04 VM. Do not run this procedure on a production Game Panel/Wings node.

The current worker is a local-only, read-only heartbeat and capacity snapshot. It does not pair with Orinoco, send remote heartbeats, retrieve customer logs, restart Wings, change Panel allocations or run arbitrary commands.

## Prerequisites

- Disposable Ubuntu Server 24.04 VM with systemd.
- Root/sudo access and outbound package access if `python3-venv` needs installing.
- A VM snapshot or other way to discard the test environment.
- A complete checkout of the PR #468 branch.

Fetch the PR branch:

```bash
git clone https://github.com/lcswolf/orinoco-ai.git
cd orinoco-ai
git fetch origin pull/468/head:pr-468
git checkout pr-468
```

## Install and verify

```bash
sudo bash scripts/install-host-worker.sh
sudo systemctl status --no-pager orinoco-host-worker.timer
sudo systemctl start orinoco-host-worker.service
sudo systemctl show orinoco-host-worker.service --property=Result --value
sudo stat -c '%a %U:%G %n' /var/lib/orinoco-host-worker/heartbeat.json
sudo python3 -m json.tool /var/lib/orinoco-host-worker/heartbeat.json
```

Expected behaviour:
- Timer is enabled and active.
- Service runs as the dedicated unprivileged `orinoco-worker` account and exits after writing one heartbeat.
- Heartbeat file is mode `600`, owned by `orinoco-worker:orinoco-worker`.
- Timer schedules an initial run 30 seconds after boot and then approximately every 90 seconds with up to 15 seconds of jitter. It uses monotonic boot/activation timers; no missed-calendar-run persistence is claimed.
- The snapshot contains bounded host facts only. RAM is host `MemAvailable`, disk is the root filesystem, and CPU capacity is advisory; none of these values verifies Panel allocations or game-storage capacity.

Inspect the unit and recent logs if the expected state differs:

```bash
sudo systemctl cat orinoco-host-worker.service
sudo systemctl cat orinoco-host-worker.timer
sudo journalctl -u orinoco-host-worker.service -n 50 --no-pager
```

## Reboot and boot-triggered timer acceptance

Record the heartbeat timestamp, reboot the disposable VM, reconnect after it starts, and verify a fresh heartbeat is written:

```bash
sudo sh -c "stat -c '%Y' /var/lib/orinoco-host-worker/heartbeat.json > /root/orinoco-heartbeat-before-reboot.txt"
sudo reboot
```

After the VM is reachable again, wait at least 45 seconds and run:

```bash
sudo systemctl is-enabled orinoco-host-worker.timer
sudo systemctl is-active orinoco-host-worker.timer
before=$(sudo cat /root/orinoco-heartbeat-before-reboot.txt)
after=$(sudo stat -c '%Y' /var/lib/orinoco-host-worker/heartbeat.json)
test "$after" -gt "$before"
sudo rm -f /root/orinoco-heartbeat-before-reboot.txt
sudo systemctl show orinoco-host-worker.service --property=Result --value
```

A missing or stale heartbeat is a failed acceptance result. Capture the service/timer status and bounded journal output locally for investigation; do not post unredacted host details publicly.

## Controlled failure and recovery

This test deliberately makes the local worker exit unsuccessfully, then restores the original file. Run only on the disposable VM:

```bash
sudo systemctl stop orinoco-host-worker.timer
sudo cp /opt/orinoco-host-worker/orinoco_host_worker/worker.py /root/orinoco-worker.py.backup
printf 'raise SystemExit(23)\n' | sudo tee /opt/orinoco-host-worker/orinoco_host_worker/worker.py >/dev/null
sudo systemctl start orinoco-host-worker.service
```

The start command should fail. Restore the worker and verify a successful run:

```bash
sudo cp /root/orinoco-worker.py.backup /opt/orinoco-host-worker/orinoco_host_worker/worker.py
sudo systemctl reset-failed orinoco-host-worker.service
sudo systemctl start orinoco-host-worker.service
sudo systemctl start orinoco-host-worker.timer
sudo systemctl is-active orinoco-host-worker.timer
sudo systemctl show orinoco-host-worker.service --property=Result --value
```

Expected result: the failed run is visible in the journal; after restoring the module, the oneshot can run successfully again and the timer can be re-enabled. This is not a test of remote recovery or service restarts.

## Rollback

The default uninstall removes the service, timer, installed code and dedicated account but preserves the private heartbeat state:

```bash
sudo bash scripts/uninstall-host-worker.sh
test ! -e /opt/orinoco-host-worker
test ! -e /etc/systemd/system/orinoco-host-worker.service
test ! -e /etc/systemd/system/orinoco-host-worker.timer
sudo test -f /var/lib/orinoco-host-worker/heartbeat.json
```

Only when the test data is no longer needed, explicitly purge the state:

```bash
sudo bash scripts/uninstall-host-worker.sh --purge-state
```

## Acceptance record

Record the VM's Ubuntu version, PR head SHA, install result, timer state before/after reboot, heartbeat freshness, controlled-failure/recovery result, rollback result and any errors. Do not include tokens, customer information or unrelated host logs.

A successful GitHub-hosted systemd install/recovery/rollback job does not replace this real VM reboot test. Do not merge or advertise the worker as production-ready until both automated and disposable-VM acceptance pass.
