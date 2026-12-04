# Updating and rolling back Orinoco

**Status: operator runbook for the preview Egg. Validate every step on a disposable Pterodactyl server before using it with important data.**

Orinoco does not update its own application image automatically. Pterodactyl controls the container image; the local Ollama model is managed separately. Keep the previous known-good image tag until the new release has passed its checks.

## Before an update

1. Confirm that the backup encryption key is available outside the VPS and configured in **Orinoco Admin → Integration credentials** (or supplied through the legacy hidden Egg fallback). Also confirm the master `ORINOCO_HOSTING_ENCRYPTION_KEY` is backed up securely.
2. Confirm that the backup scheduler's status file reports a recent successful backup:
   `/home/container/data/backups/.scheduler-status.json`.
3. Confirm that the corresponding `.oribak` file exists locally. If S3 upload is configured, confirm the status reports a verified upload and that the object exists in the private bucket.
4. Record the current container image tag, Egg settings, model name, and any environment-supplied secrets. The backup does not contain environment variables or Ollama model weights.
5. Do not proceed if the latest backup failed, cannot be verified, or its encryption key is unavailable.

The scheduler normally creates backups at 03:00 in the configured timezone and retains 14 days locally. For a critical upgrade, use a fresh backup rather than relying only on the previous night's copy.

## Creating a one-off backup with Pterodactyl

The Pterodactyl console is attached to Supervisor, not an interactive shell. To run a one-shot CLI command, temporarily change the server's **Startup Command** in the Panel to the command below, start the server, wait for the command to finish and record the backup path from its JSON output, then restore the normal startup command. The update helper creates the encrypted backup, verifies it and uploads it when S3 is configured:

```text
python -m orinoco.updates prepare
```

For verification, repeat with:

```text
python -m orinoco.backups verify /home/container/data/backups/your-backup-file.oribak
```

For an off-site upload, use:

```text
python -m orinoco.backups upload /home/container/data/backups/your-backup-file.oribak
```

These commands run as the normal unprivileged container user. Do not change the image or delete existing backups until the operation succeeds.

## Publishing and applying an application image update

Orinoco provides two moving image tags:

- `ghcr.io/lcswolf/orinoco-ai:latest-stable` — approved releases for normal use.
- `ghcr.io/lcswolf/orinoco-ai:latest-beta` — preview builds for testing.

The Pterodactyl Egg offers both images, with stable listed first. Select the channel once in the server's Startup settings. Existing servers currently pinned to an old `sha-...` image need a one-time change to `latest-stable` or `latest-beta`. After that, the image field does not need changing for each release.

### Publishing a beta or stable image

1. Open the GitHub repository and select **Actions → Publish Orinoco container image → Run workflow**.
2. Choose **beta** to publish the selected branch as `latest-beta`. This is the normal route for test builds.
3. Choose **stable** only after the release has been approved and merged. The workflow rejects stable publishing from anything other than `main` or `master`.
4. Wait for the workflow to complete successfully. It also publishes an immutable `sha-<commit>` tag for rollback.

A pull request build does not publish either moving tag. The publish workflow is deliberately manual.

### Updating a Pterodactyl server

1. Confirm that the fresh encrypted backup and its key are available, as described above.
2. Stop the Orinoco server.
3. Confirm the server's Docker image is set to `ghcr.io/lcswolf/orinoco-ai:latest-stable` or `ghcr.io/lcswolf/orinoco-ai:latest-beta`, depending on the channel you chose. Do not change this on every release.
4. Start the server. Wings refreshes the image when starting the server; watch the console for the image pull and startup messages. Do not use the Egg's **Reinstall** action as an application update mechanism: reinstall runs the Egg installation script, whereas changing the image is handled when Wings starts the server.
5. If the release includes a database migration, follow the migration step below before starting the normal Supervisor command. Do not change the Ollama model at the same time.
6. Check `/healthz` and `/readyz`, then test sign-in, chat, conversation history, memories, documents and any enabled integrations.
7. Keep the immutable `sha-<commit>` tag from the previous working release recorded until the new version has passed its checks.

If the server does not show an image pull on startup, stop and start it once more and check the Wings console/logs before proceeding. Do not delete the persistent server directory.

### Database migration when required

If the release notes identify a database migration, temporarily set the Panel's **Startup Command** to the migration command below, using the fresh backup path created in the pre-update step. Start the server once and wait for the migration command to exit successfully:

If migration or its post-migration integrity checks fail, Orinoco now attempts to restore the verified pre-migration backup automatically while the application is stopped. Confirm the console explicitly reports that the backup was restored, then check the database and files before retrying. If the console says automatic restore also failed, do not start Supervisor; follow the manual restore procedure in the rollback section below.

```text
python -m orinoco.updates migrate --backup /home/container/data/backups/your-pre-update-backup.oribak
```

After a successful migration, restore the normal startup command:
`supervisord -n -c /opt/orinoco/docker/supervisord.conf`, then start the server and complete the checks above.

## Rolling back

A newer application may have upgraded the SQLite schema. An older image intentionally refuses to open a database with a newer schema version. Restore the pre-update backup **before** starting the older image.

1. Stop the Orinoco server.
2. Make sure the previous image tag is available.
3. Ensure the encrypted backup file is present under `/home/container/data/backups`. If it is only in object storage, download it from the private bucket using the provider's authenticated tools; Orinoco's current CLI uploads but does not download remote backups.
4. Temporarily set the Panel's **Startup Command** to the restore command below, start the server once, and wait for the one-shot process to exit:

```text
python -m orinoco.backups restore /home/container/data/backups/your-backup-file.oribak --confirm
```

5. Restore the normal startup command:
   `supervisord -n -c /opt/orinoco/docker/supervisord.conf`.
6. Set the Docker image back to the previous known-good version tag and start Orinoco.
7. Check `/healthz`, `/readyz`, sign-in, chat, memories and documents. Keep the generated `.pre-restore` recovery copies until the restored installation has been checked.

The restore command validates the encrypted archive and SQLite integrity before replacing data. It leaves recovery copies of the previous database, document directory and file-based session secret. Restore must not run while the web application is active.

## Important recovery boundaries

- The backup encryption key is required to verify or restore a backup. Store it separately from the VPS and object-storage bucket.
- If `ORINOCO_SECRET_KEY` is supplied through the environment, preserve that value separately; it cannot be read back from the process environment for inclusion in a backup.
- S3 credentials and other Egg/environment variables are not included in the backup.
- Ollama model weights are excluded and must be downloaded again if the persistent model directory is lost.
- Local backup retention is automatic. Configure a separate lifecycle policy for remote bucket retention.
- A Pterodactyl backup stored on the same VPS is not an off-site recovery copy.

## Release gate

This runbook is not a substitute for a real rollback drill. Before a production release, test the full upgrade and rollback sequence on a disposable Panel server, including an actual restore of the database, documents and session secret. Do not publish the `stable` image until that test has passed.
