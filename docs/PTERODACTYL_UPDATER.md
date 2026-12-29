# Panel and Wings updater

This helper is for **native Linux Pterodactyl installations**. It is deliberately conservative: it updates Wings, provides a read-only preflight, and invokes the Panel's own updater only when an operator explicitly confirms that the installation is already on 2.x.

## Install the helper

From a checked-out Orinoco repository:

```bash
sudo install -m 0755 scripts/pterodactyl-updater.sh scripts/verify-wings-release.py /usr/local/sbin/
sudo ln -sf /usr/local/sbin/pterodactyl-updater.sh /usr/local/sbin/pterodactyl-updater
```

Run the read-only preflight first:

```bash
sudo pterodactyl-updater check
```

Optional path overrides are supported:

```bash
sudo PANEL_DIR=/srv/panel WINGS_BIN=/usr/local/bin/wings pterodactyl-updater check
```

## Update Wings

Update only to an explicitly pinned official Wings release:

```bash
sudo pterodactyl-updater wings v1.13.6 --confirm-maintenance
```

There is deliberately no `latest` mode. Choose and review the exact release version before running the command. The helper then requires an interactive confirmation: type `MAINTENANCE` after reviewing the service interruption and agreed maintenance window. Non-interactive invocations fail closed.

The helper:
1. Requires root, an active Wings systemd service, Docker CLI access for a read-only, 10-second-bounded running-container count, a supported x86-64 or ARM64 host, and the existing binary.
2. Fetches immutable release metadata for the exact `vX.Y.Z` tag from the official GitHub API over HTTPS.
3. Requires GitHub's release asset metadata to contain a SHA-256 digest for the exact architecture-specific binary. Missing, malformed or duplicate asset metadata fails closed.
4. Downloads the exact versioned binary and verifies its bytes against that SHA-256 digest before creating the backup or stopping Wings.
5. Checks that the verified asset is a non-empty ELF executable.
6. Displays a maintenance impact preview with the current running Docker container count and the expected Wings API/control interruption; if Docker cannot be queried within 10 seconds, the update aborts.
7. Saves the existing binary in `/var/backups/pterodactyl-updater/`.
8. Replaces the binary and starts Wings.
9. Restores the previous binary automatically if Wings does not return to an active state.

The adjacent `verify-wings-release.py` helper performs the metadata and digest checks using only Python's standard library. Keep it beside the shell updater. If GitHub does not provide a valid SHA-256 digest for the requested release asset, the update aborts; there is no checksum bypass or fallback to `latest`.

It does not change `/etc/pterodactyl/config.yml`, node settings, Docker, firewall rules or game server files. The Wings service is briefly restarted; running game server containers should remain running, but the Wings API/control connection is interrupted during maintenance. Plan an explicit maintenance window, confirm it interactively, and verify node and game-server health afterwards. Keep the saved binary until the node has been checked.

## Update an existing Panel 2.x installation

First create and verify a database backup and a protected copy of the Panel `.env` file. Then:

```bash
sudo pterodactyl-updater panel-2x --confirm-panel-2x --backup-confirmed
```

This invokes the official Panel 2.x `php artisan p:upgrade` command. The two flags are deliberate operator acknowledgements; the helper does not infer the Panel major version from an unreliable local marker. **Only use this command after independently verifying that the installed Panel is already 2.x.** The upstream 2.x updater checks the downloaded archive's major version before applying it.

Afterwards, check:
- Panel administrator and customer login.
- Queue worker and cron schedule.
- Node status and Wings connectivity.
- Server console, file manager, SFTP and backups.
- WHMCS provisioning and suspension, if connected.
- Orinoco's supported API integration.

## Upgrade Panel 1.x to 2.0

**This is not an in-place update and is intentionally not automated by this helper.** Do not run `php artisan p:upgrade` or the Panel 1.x update procedure to cross the major-version boundary.

The official migration installs 2.0 in a new directory alongside 1.x, migrates the database, then switches directories. The existing 1.x directory is retained for rollback. It requires preparation beyond what a generic script can safely infer, including:
- Updating 1.x to the latest 1.x release first.
- PHP 8.3+ and the `intl` extension.
- Checking database compatibility (officially tested with MariaDB 10.11/11 and MySQL 8/9).
- Checking billing modules for removed Application API Nest endpoints.
- Backing up the database, `.env` (especially `APP_KEY`) and application files.
- Reviewing custom themes, add-ons and extensions.
- Updating the web server configuration with the 2.x `/assets/` block.
- Planning a database-aware rollback.

Test the migration on an isolated copy before production. The copy must not be able to contact live Wings nodes, mail, backup storage or webhooks; use a separate Redis instance and keep its queue worker and cron stopped until the copy is reviewed.

Follow the official, versioned procedure rather than copying commands from an old release:
- [Upgrade from 1.x to 2.0](https://docs.pterodactyl.io/v2/upgrading/upgrading-from-v1)
- [Test the upgrade on a copy](https://docs.pterodactyl.io/v2/upgrading/testing-the-upgrade)
- [Update an existing 2.x Panel](https://docs.pterodactyl.io/v2/panel/updating)
- [Update Wings](https://docs.pterodactyl.io/v2/wings/upgrading)

## Safety boundaries

- This helper is not a Panel installer and does not create nodes or servers.
- It never runs game server install scripts.
- It never changes node configuration or customer server files.
- It does not automate the 1.x to 2.0 database migration or rollback.
- Remote maintenance job envelopes do not allow `wings.restart`; this script is an explicit local administrator operation.
- Do not use it with a containerised Panel; update the image using that deployment's documented process.
- Always test on a disposable environment before production.
