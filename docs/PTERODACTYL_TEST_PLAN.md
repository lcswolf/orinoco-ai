# Orinoco Pterodactyl deployment test plan

**Status: prepared; live execution requires a disposable Panel host and an image built from the exact source commit being tested.**

This runbook is for the first live validation of the Orinoco PTDL_v1 Egg on Pterodactyl Panel 1.13.0. It is deliberately separate from the automated container smoke test: CI can validate the image and scripts, but it cannot prove that a real Panel, Wings daemon, allocation, server volume, proxy or host behaves correctly.

> **Image/source preflight (2026-11-28):** The checked-in Egg is structurally valid and pins an immutable image, but that image is not built from today's `main`. Egg import and variable review can be done ahead of time; wait for the approved current-main image before creating/starting the test server. Publishing a replacement image is a separate approval-gated action.

Do not use a production server or real personal data for this rehearsal. Do not publish an image or deploy to a public VPS as part of repository preparation.

## 1. Entry criteria

Do not begin the live test until every item below is true:

- [ ] A disposable Linux host is available with a supported Pterodactyl Panel 1.13.0 and Wings installation.
- [ ] The exact Orinoco image under test has been built and made available to that host. The Egg currently pins `ghcr.io/lcswolf/orinoco-ai:sha-bcbd697a18dafc7edde55127d28554faad487539`. That image corresponds to an older source snapshot: current `main` (`03c7de09b4d82980cddd4e8b3cbf49c34c4c753b`) is 33 commits ahead and includes later runtime changes. Do not use the pinned image to claim current-main acceptance. Build/publish a new immutable image from the approved current SHA before starting the server.
- [ ] The image's source commit, image digest and build/smoke workflow run are recorded.
- [ ] The Egg JSON has been imported into a dedicated test Nest and reviewed before server creation.
- [ ] A spare allocation is available and its port is recorded.
- [ ] If backup/restore is included in this test window, a unique backup encryption key has been generated using the browser generator and stored outside the test server. For the initial app-only smoke test, leave backup features disabled and the key blank. Never commit or paste a key into an issue or log.
- [ ] The test operator has a way to access the Panel, Wings logs and host/container logs.
- [ ] The test server contains no valuable user data. Confirm that deleting the test server and its volume is acceptable.

If the Panel, Wings or image is not ready, stop here. Do not work around an unavailable image by silently substituting a different tag.

## 2. Import and create the test server

1. Record the Panel version and Wings version.
2. Import `egg/egg-orinoco.json` into a dedicated test Nest.
3. Confirm the Egg is recognised as PTDL_v1 and that all variables render with the intended defaults and descriptions.
4. Check that the image reference matches the exact image digest selected for this rehearsal.
5. Create a disposable server using the Egg and assign one available allocation.
6. For the initial app smoke test, leave backup features disabled and the backup key blank. Configure a unique backup key only when the backup/restore portion is explicitly being tested; never place it in startup commands or public notes.
7. For a low-memory first boot, override the Egg defaults: `AI_MODEL=qwen2.5:0.5b`, `AUTO_DOWNLOAD_MODEL=false`, `MODEL_CONTEXT=1024` and `AI_CONCURRENCY=1`. Start app-only first; attempt model download only after app and Panel checks pass and available RAM/disk have been measured.
8. Record the server UUID, allocation, image digest and configuration with secrets redacted.

**Pass condition:** Egg imports without schema errors; server is created with the intended image, startup command, variables and allocation. No secret is exposed in the normal user-visible variable list or logs.

## 3. Install, start and network access

- [ ] Installation script completes successfully and creates the expected persistent data directories.
- [ ] First start launches Supervisor and all expected programs.
- [ ] The web service binds to the allocated `SERVER_PORT` on `0.0.0.0`.
- [ ] The application responds on the host's public IP and allocated port, using HTTP only for this isolated initial connectivity check.
- [ ] `/healthz` reports liveness.
- [ ] `/readyz` reports not-ready while the model is absent or still downloading, then ready after model initialisation succeeds.
- [ ] The browser can sign in and complete a basic chat request after the model is ready.
- [ ] Stop and start the server through the Panel; confirm the service returns without manual shell intervention.
- [ ] Restart the container and confirm the selected model and application data persist.

Record the exact allocation and the externally observed URL. Direct IP-and-port access is a required product path; do not treat a working subdomain as a substitute.

## 4. Model download and failure recovery

- [ ] With automatic download enabled, observe the selected allowlisted model being downloaded to persistent model storage.
- [ ] Confirm Ollama listens only on container loopback at `127.0.0.1:11434`; it must not be exposed through the Pterodactyl allocation.
- [ ] Confirm cloud features are disabled and no external inference provider is contacted.
- [ ] Complete a short chat prompt and verify a response is generated locally.
- [ ] Restart the server and confirm the model is reused rather than downloaded again.
- [ ] On a separate disposable run, test a deliberately invalid/unavailable model setting and confirm startup fails visibly without an infinite restart loop.
- [ ] On another disposable run, interrupt model download or temporarily make the model registry unavailable; confirm bounded retries, clear logs and recoverability after the underlying issue is fixed.

Do not simulate failures on a server containing data that must be retained.

## 5. Persistent data and account isolation

- [ ] Confirm the SQLite database is stored under the server volume, not in an ephemeral container layer.
- [ ] Confirm model weights, private documents and backups are stored under the expected persistent data directories.
- [ ] Create two test accounts and verify conversations, memories and private documents remain isolated.
- [ ] Restart the container and verify both accounts' test data remains available.
- [ ] Confirm the container runs as a non-root user and application code is not writable by the runtime account.
- [ ] Confirm Ollama's API port is not reachable from outside the container.

Use synthetic test data only. Delete the test accounts and files after the rehearsal.

## Panel-first operations acceptance

The operational goal is to manage Orinoco through Pterodactyl Panel and the Orinoco web interface, without SSH or Docker commands after the VPS, Panel and Wings infrastructure is ready. See [Panel-first Management](PANEL_MANAGEMENT.md).

- [ ] Create the first administrator using the browser setup flow armed from a hidden Panel variable; confirm CSRF enforcement, token expiry, failed-attempt throttling and no SSH, Docker exec, TTY or password in console logs.
- [ ] Confirm first-run setup refuses a second bootstrap after an account exists, the token expires 30 minutes after application start, and the Panel variable is cleared after successful setup.
- [ ] Arm administrator recovery with the hidden Panel variable, recover the existing admin through the browser, confirm token expiry and durable replay rejection after a restart, and verify all old sessions are revoked.
- [ ] Generate the backup encryption key in the administrator browser settings over HTTPS; confirm the key is URL-safe base64 decoding to 32 bytes, is never sent to the server or written to logs, and can be copied into the hidden Egg variable and stored off-server.
- [ ] Change supported Egg variables in the Panel and confirm the running service applies them after restart.
- [ ] Use the Panel console and file manager for normal logs and file operations without shell access.
- [ ] Run backup, verification, restore, migration and rollback using the documented Panel maintenance workflow; confirm the server returns to normal startup afterwards.
- [ ] Confirm every routine operational step in the user guide can be completed without SSH or Docker commands.
- [ ] Record any remaining host-level SSH task separately as infrastructure provisioning, not Orinoco application administration.

## 6. Backup, restore and update recovery

- [ ] Generate a local encrypted backup through the documented CLI.
- [ ] Verify the backup using the same protected key.
- [ ] Confirm the backup contains the database and document data, but does not contain model weights.
- [ ] Copy one encrypted backup off the test host through an approved secure method.
- [ ] Stop the application and rehearse restore into a disposable data volume.
- [ ] Verify account data, conversations, memories and documents after restore.
- [ ] Test a deliberately invalid backup and confirm it is rejected without damaging live data.
- [ ] Rehearse the documented update path with a pre-migration backup.
- [ ] On a disposable copy only, inject a migration/post-check failure and verify rollback or the documented manual recovery instructions.
- [ ] Confirm the backup key is available independently of the VPS and is not stored only on the server being backed up.

Record restore duration, backup size, result and any manual steps. A backup that has never been restored is not yet proven recoverable.

## 7. Proxy, TLS and private access

Run these checks only after the direct allocation test passes:

- [ ] Configure the documented reverse-proxy topology and verify the public domain over valid HTTPS.
- [ ] Verify HTTPS access through the public IP on the documented alternate port, if that access path is enabled for the test.
- [ ] Confirm proxy request-body limits, login/chat rate limits and model timeout behaviour.
- [ ] Measure the actual connecting proxy peer address from inside the Orinoco container before setting `ORINOCO_TRUSTED_PROXY_IPS`.
- [ ] Confirm spoofed `X-Forwarded-For` values from an untrusted peer do not change the observed client address.
- [ ] Verify Tailscale Serve access is tailnet-only and that Funnel/public exposure is not enabled.
- [ ] Confirm the Ollama port and internal application port are not accidentally exposed by host firewall or proxy rules.

Do not guess the trusted proxy address or copy an example address into production configuration.

## 8. Resource and operational checks

Record CPU, memory and disk use during first model download, idle operation and a short chat session.

- [ ] Confirm the selected model can load within the configured memory limit.
- [ ] Confirm disk space is sufficient for the model, database, documents and backup retention.
- [ ] Confirm the daily backup scheduler starts and reports its status.
- [ ] Confirm backup retention does not prune old backups after a failed backup or failed required remote upload.
- [ ] Confirm logs are visible in the Panel console and do not contain passwords, session cookies, backup keys or private document contents.
- [ ] Stop/restart the server and verify child processes are terminated cleanly.

The planned small VPS is a constrained target. If memory pressure, OOM termination or disk exhaustion occurs, record the exact configuration and measurements; do not increase resource assumptions without checking the hosting budget.

## 9. Browser and accessibility checks

Use the manual browser matrix in [PRE_RELEASE_AUDIT.md](PRE_RELEASE_AUDIT.md) after the app is reachable. Test on real iOS Safari and Android Chrome devices as well as desktop Chrome, Firefox and Edge. Record OS/browser versions, viewport sizes, keyboard/screen-reader checks and defects.

## Welsh and English language acceptance

Complete the [language and local-model evaluation checklist](LANGUAGE_SUPPORT.md) before selecting the default model or marking bilingual support complete.

- [ ] Automatic mode answers equivalent Welsh and English prompts in the matching language.
- [ ] Switch from Welsh to English and back within one conversation; meaning and context remain intact.
- [ ] Welsh spelling, names and diacritics are preserved.
- [ ] English preference replies in English; Welsh preference replies in Welsh.
- [ ] A direct one-turn language request is honoured without changing the saved preference.
- [ ] Language preference and memory remain private to each account; changing language does not create a separate memory store.
- [ ] Welsh sensitive-memory cases are rejected by the local filter; safe Welsh preferences can still be saved.
- [ ] Score the selected local model in both languages and record the model tag, context, host resources and results. Do not claim model quality based on prompt instructions alone.

## 10. Evidence and sign-off

Complete this table during the rehearsal:

| Field | Result |
|---|---|
| Date and operator | Pending |
| Panel version | Pending |
| Wings version | Pending |
| Host OS / architecture | Pending |
| Orinoco source commit | Pending |
| Container image digest | Pending |
| Egg import | Not run |
| Server install/start/stop | Not run |
| Direct IP and port | Not run |
| Model download and local chat | Not run |
| Persistent volume | Not run |
| Backup and restore | Not run |
| Public HTTPS proxy | Not run |
| Tailscale-only access | Not run |
| Browser/device matrix | Not run |
| Outstanding defects | Pending |

A live test is complete only when each applicable check has evidence and failures have been fixed and retested. Keep this document updated with the actual versions, outcomes and links to non-secret logs. Do not mark a check passed based only on source inspection or CI.

## 11. Teardown

1. Export the non-secret test evidence.
2. Revoke temporary credentials and remove test accounts.
3. Delete the disposable Pterodactyl server and its volume after confirming no evidence or backup is still needed.
4. Securely remove the test backup key and any temporary credentials according to the operator's retention policy.
5. Confirm no temporary public image tag, firewall opening, DNS record or proxy route remains unintentionally enabled.


## Discord staging image and live acceptance (requires disposable host and user-side secret configuration)

The manual staging-only publisher is [Publish Discord staging image](../.github/workflows/publish-discord-staging.yml). It can be run from the `main` branch after the workflow PR is merged. It publishes only `ghcr.io/lcswolf/orinoco-ai:staging-discord-<full commit SHA>` and does not move `stable`. Use the exact tag and digest shown in the workflow run; do not use `stable` for this test.

Before provisioning a test host, confirm the target region and a maximum hourly/monthly spend limit. Linode credit does not remove the need to confirm any billable amount. Do not use the existing game-server VPS.

## Discord text-worker acceptance (requires disposable staging host and user-side secret configuration)

- [ ] Keep `ENABLE_DISCORD=false` and verify the worker exits without installing its optional venv or connecting.
- [ ] Enable Discord only on a disposable staging Orinoco instance and configure `DISCORD_TOKEN` as a hidden secret; never include it in logs or diagnostics.
- [ ] Verify slash commands `/link`, `/unlink`, and `/status` are available in bot DMs only.
- [ ] Link two separate Orinoco users and verify their memories, documents, preferences and conversations never cross.
- [ ] Confirm DMs and unconfigured channels are ignored; mention-only is the default.
- [ ] Enable one channel in natural mode only after Message Content Intent is approved/enabled in the Discord Developer Portal, then restart Orinoco.
- [ ] Test queue-full, duplicate event, user/channel rate limit, reconnect and worker restart behaviour.
- [ ] Unlink a user and disable a channel while a response is queued; verify no reply is emitted after revocation.
- [ ] Verify Welsh and English replies follow each linked user's Orinoco language preference.
- [ ] Confirm no token, linking code, message content, prompt or response is written to logs.


## Discord text-worker acceptance (requires explicit staging approval)

- [ ] Keep `ENABLE_DISCORD=false` and verify the worker exits without installing its optional venv or connecting.
- [ ] Enable Discord only on a disposable staging Orinoco instance and configure `DISCORD_TOKEN` as a hidden secret; never include it in logs or diagnostics.
- [ ] Verify slash commands `/link`, `/unlink`, and `/status` are available in bot DMs only.
- [ ] Link two separate Orinoco users and verify their memories, documents, preferences and conversations never cross.
- [ ] Confirm DMs and unconfigured channels are ignored; mention-only is the default.
- [ ] Enable one channel in natural mode only after Message Content Intent is approved/enabled in the Discord Developer Portal.
- [ ] Test queue-full, duplicate event, user/channel rate limit, reconnect and worker restart behaviour.
- [ ] Unlink a user and disable a channel while a response is queued; verify no reply is emitted after revocation.
- [ ] Verify Welsh and English replies follow each linked user's Orinoco language preference.
- [ ] Confirm no token, linking code, message content, prompt or response is written to logs.
