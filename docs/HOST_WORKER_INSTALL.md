# Host Worker Ubuntu 24.04 Install and Acceptance Runbook

**Status:** Independent Host Worker release and disposable-host acceptance procedure. The worker is a separately versioned component; it is not included in the Orinoco application image. Until secure pairing and fleet monitoring are implemented and accepted, use only a disposable Ubuntu 24.04 host. Never install or run recovery tests on a production Game Panel/Wings node.

The current worker is a local-only, read-only heartbeat and capacity snapshot. It does not pair with Orinoco, send remote heartbeats, retrieve customer logs, restart Wings, change Panel allocations or run arbitrary commands.

## Prerequisites

- Disposable Ubuntu Server 24.04 VM with systemd.
- Root/sudo access and outbound package access if `python3-venv` needs installing.
- A VM snapshot or other way to discard the test environment.
- A separately published Host Worker release archive and its SHA-256 checksum file.
- A disposable Orinoco beta for later UI/pairing acceptance; do not assume the current application can pair or monitor the local worker.

Download the exact versioned archive from the [Host Worker releases](https://github.com/lcswolf/orinoco-ai/releases) page. Verify it against the matching `SHA256SUMS` file before extracting. The admin UI already contains a version-pinned, checksum-verifying bootstrap generator, but it intentionally remains unavailable until the exact published archive SHA-256 is pinned in the Orinoco application. Until that digest is configured and the release is approved, use this runbook only with a manually verified package on a disposable VM; do not treat the disabled UI state as an installation failure. Transfer the verified archive to the disposable Ubuntu 24.04 VM, then extract it:

```bash
mkdir -p "$HOME/orinoco-host-worker-test"
tar -xzf orinoco-host-worker-bundle.tar.gz -C "$HOME/orinoco-host-worker-test"
cd "$HOME/orinoco-host-worker-test/host-worker"
```

The archive is built and published independently by `.github/workflows/host-worker-release.yml`. It contains the worker source, systemd units and guarded install/recovery/uninstall scripts. The Orinoco application image does not contain the worker or its privileged installer. The installer runs only when an administrator explicitly executes it on the target host.

## Install and verify

The installer requires explicit administrator privilege on the target host. Orinoco never receives root credentials and never runs this script from its web process.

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

After the VM is reachable again, wait at least 45 seconds and run these commands **one at a time**:

```bash
sudo systemctl is-enabled orinoco-host-worker.timer
sudo systemctl is-active orinoco-host-worker.timer
sudo cat /root/orinoco-heartbeat-before-reboot.txt
sudo stat -c '%Y' /var/lib/orinoco-host-worker/heartbeat.json
sudo systemctl show orinoco-host-worker.service --property=Result --value
```

The post-reboot timestamp must be a larger integer than the saved pre-reboot timestamp, the timer must be active, and the service result must be `success`. Avoid combining shell assignments with copied terminal output; inspect each timestamp separately if a comparison command reports an empty value. Remove the saved timestamp after recording the result:

```bash
sudo rm -f /root/orinoco-heartbeat-before-reboot.txt
```

A missing or stale heartbeat is a failed acceptance result. Capture the service/timer status and bounded journal output locally for investigation; do not post unredacted host details publicly.

## Controlled failure and recovery

The recovery test now manages its own temporary backup and cleanup. It injects the expected exit code 23, verifies systemd detects the failure, restores the original worker, checks a successful run and newer heartbeat, then restores the timer's prior enabled/active state. The original worker is restored automatically even if an assertion fails.

Run this single command only on the disposable VM:

```bash
sudo bash scripts/test-host-worker-recovery.sh
```

Expected output includes:
- `PASS: systemd detected the deliberate worker failure.`
- `PASS: original worker recovered and heartbeat advanced (... -> ...).`

If the script reports a failure, inspect the service and timer without manually editing the installed worker:

```bash
sudo systemctl status --no-pager -l orinoco-host-worker.service
sudo journalctl -u orinoco-host-worker.service -n 50 --no-pager
sudo systemctl is-active orinoco-host-worker.timer
```

The script restores the original worker and the timer's previous state on exit. If cleanup itself reports a problem, do not proceed to rollback; inspect the journal and restore from the repository checkout before continuing. This is not a test of remote recovery or service restarts.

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

The GitHub-hosted Ubuntu 24.04 install/recovery/rollback job has passed on the PR head. The real reboot/boot-triggered timer check is intentionally deferred until the worker is integrated into the unified Orinoco beta. Run this acceptance against that integrated build, then record the exact beta tag and commit. Passing this procedure alone does not make the worker production-ready; pairing, remote authorisation, operational security review and the remaining release gates must also pass.
