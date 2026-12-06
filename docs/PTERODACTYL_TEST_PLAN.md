# Orinoco Pterodactyl deployment test plan

**Status: prepared; live execution requires a disposable Panel host and an image built from the exact source commit being tested.**

This runbook is for live validation of the Orinoco PTDL_v1 Egg, using Panel 1.13.0 as the current project test baseline. It is not the latest upstream 1.x release; see the version note in [Pterodactyl Egg](PTERODACTYL_EGG.md) and repeat compatibility checks on the latest stable 1.x before production. It is deliberately separate from the automated container smoke test: CI can validate the image and scripts, but it cannot prove that a real Panel, Wings daemon, allocation, server volume, proxy or host behaves correctly.

> **Current published beta:** version `0.1.0-beta.25`, source commit `59368ab0e470d4c2262bf3c3272995b89645ad3b`, published successfully by [workflow run 47548382884](https://github.com/lcswolf/orinoco-ai/actions/runs/47548382884). Immutable image: `ghcr.io/lcswolf/orinoco-ai:sha-59368ab0e470d4c2262bf3c3272995b89645ad3b`. OCI index digest: `sha256:61d03b0ca1431317e0a029abcb4808fa04c650f31bc1fa97fb2df42c00eccd0d`. Moving beta tags are `ghcr.io/lcswolf/orinoco-ai:latest-beta` and `:beta`. Verify the immutable image digest on the disposable test node before acceptance. CI and publication do not prove live Panel/Wings behaviour.

Do not use a production server or real personal data for this rehearsal. Do not publish an image or deploy to a public VPS as part of repository preparation.

## 1. Entry criteria

Do not begin the live test until every item below is true:

- [ ] A disposable Linux host is available with a supported Pterodactyl Panel 1.13.0 and Wings installation.
- [ ] Publish a fresh immutable beta image from the exact accepted `main` commit, record its source SHA, image tag and OCI digest above, and confirm an anonymous pull by the disposable test node before creating the server. Do not substitute a historical image. The Egg's repository pin is intentionally not rewritten for this one-off image; use the per-server Docker image override.
- [x] The image's source commit, image digest and publish workflow run are recorded above after publication.
- [x] The project owner has imported the Egg JSON through the Panel mobile interface. Before server creation, review the imported variables and confirm the expected version and defaults.
- [ ] A spare allocation is available and its port is recorded.
- [ ] If backup/restore is included in this test window, a unique backup encryption key has been generated using the browser generator and stored outside the test server. For the initial app-only smoke test, leave backup features disabled and the key blank. Never commit or paste a key into an issue or log.
- [ ] The test operator has a way to access the Panel, Wings logs and host/container logs.
- [ ] The test server contains no valuable user data. Confirm that deleting the test server and its volume is acceptable.

If the Panel, Wings or image is not ready, stop here. Do not work around an unavailable image by silently substituting a different tag.

## 2. Import and create the test server

1. Record the Panel version and Wings version.
2. Import `egg/egg-orinoco.json` into a dedicated test Nest.
3. Confirm the Egg is recognised as PTDL_v1, imports successfully and routine application variables are hidden and non-editable on the server Startup page; verify the hidden defaults and descriptions in the imported Egg definition.
4. Check that the image reference matches the exact image digest selected for this rehearsal.
5. Create a disposable server using the Egg and assign one available allocation.
6. For the initial app smoke test, leave backup features disabled and the backup key blank. Configure a unique backup key only when the backup/restore portion is explicitly being tested; never place it in startup commands or public notes.
7. Use the intended baseline: the hidden Egg bootstrap defaults should select `qwen3:4b-instruct`, automatically download it, use a 4096-token context and keep one model generation at a time. Routine application values are not set in Pterodactyl Startup; after first-admin setup, verify and change them in Orinoco Admin → AI & performance. The model weights are downloaded separately from the application image into `/home/container/data/models`; the first download can take several minutes and requires outbound access to the Ollama model registry. Do not disable automatic download for the normal end-to-end test. For an isolated app-only diagnostic, change automatic download in Orinoco Admin, restart, and restore it afterwards.
8. Record the server UUID, allocation, image digest and configuration with secrets redacted.

**Pass condition:** Egg imports without schema errors; server is created with the intended image, startup command, variables and allocation. No secret is exposed in the normal user-visible variable list or logs.

## 3. Install, start and network access

- [ ] Installation script completes successfully and creates the expected persistent data directories.
- [ ] First start launches Supervisor and all expected programs.
- [ ] The web service binds to the allocated `SERVER_PORT` on `0.0.0.0`.
- [ ] The application responds on the host's public IP and allocated port, using HTTP only for this isolated initial connectivity check.
- [ ] `/healthz` reports liveness.
- [ ] `/readyz` reports HTTP 503 while the model is absent or still downloading, then reports ready after model initialisation succeeds. The web interface may load before the model download finishes; that alone does not mean the model is installed.
- [ ] The browser can sign in and complete a basic chat request after the model is ready.
- [ ] Stop and start the server through the Panel; confirm the service returns without manual shell intervention.
- [ ] Restart the container and confirm the selected model and application data persist.

Record the exact allocation and the externally observed URL. Direct IP-and-port access is a required product path; do not treat a working subdomain as a substitute.

## 4. Model download and failure recovery

- [ ] With the effective Orinoco model set to `qwen3:4b-instruct` and automatic download enabled, observe `Waiting for the local Ollama API...`, then `Downloading model qwen3:4b-instruct into persistent storage...` and `Model qwen3:4b-instruct downloaded successfully.` (or the already-present message on later starts).
- [ ] Confirm Ollama listens only on container loopback at `127.0.0.1:11434`; it must not be exposed through the Pterodactyl allocation.
- [ ] Confirm cloud features are disabled and no external inference provider is contacted.
- [ ] Complete a short chat prompt and verify a response is generated locally.
- [ ] Restart the server and confirm the model is reused rather than downloaded again.
- [ ] On a separate disposable run, test a deliberately invalid/unavailable model setting and confirm startup fails visibly without an infinite restart loop.
- [ ] On another disposable run, interrupt model download or temporarily make the model registry unavailable; confirm bounded retries, clear logs and recoverability after the underlying issue is fixed.

Do not simulate failures on a server containing data that must be retained.

## Chat response and diagnostics regression checks

Run these checks after the selected local model reports ready. Record the exact image commit, digest, model tag and context setting.

- [ ] Send a short greeting (for example, `Peekaboo`) and confirm the browser receives a normal user-facing reply.
- [ ] Confirm the assistant does not expose internal analysis, drafting notes, hidden instructions or planning text.
- [ ] Repeat with a Welsh prompt and an English prompt; confirm the reply follows the requested language without leaking language-detection or translation notes.
- [ ] If the browser reports `Load failed`, capture the Orinoco application log entries around the request and correlate them with the request ID. An Ollama GIN HTTP 200 entry alone is not a pass: it only confirms Ollama answered its local HTTP request.
- [ ] Confirm an empty, oversized or rejected internal-draft response produces a controlled user-safe error and is not persisted as an assistant chat message.
- [ ] Open **Administration → Diagnostics**, run the read-only checks and download the support bundle. Inspect it using synthetic test strings and confirm prompts, replies, memories, documents, credentials and free-form exception text are absent.
- [ ] If the metadata-only error-log download is present in the tested build, verify it contains only allowlisted event metadata and never private chat text or raw exception content. Mark it Not available / Not tested if the feature is not included in the image.

Do not mark these checks passed from source inspection alone. The browser workflow and the exact published image must be exercised on the disposable Panel instance.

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
- [ ] Measure the actual connecting proxy peer address from inside the Orinoco container before adding it to Orinoco Settings → Privacy & security.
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
- [ ] During a controlled disposable load test, verify sustained CPU usage at or above 90% of the container quota for two completed requests emits one `performance.high_cpu` warning; confirm the admin error-log download shows the measured percentage, allocated CPU count and inference thread count without chat content.
- [ ] Reduce CPU pressure below 80%, repeat the load test and confirm a later sustained high-CPU period can generate a fresh warning without flooding the log.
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


## 12. Discord staging image and text-worker acceptance

The beta publisher is the manual [Publish Orinoco container image](../.github/workflows/publish-container.yml) workflow. The image and digest recorded at the top of this plan are the current published candidate. Publishing does not deploy the application, alter the Pterodactyl server or prove that a node can pull the image. Use the immutable tag and verify its digest before acceptance.

Before provisioning a test host, confirm the target region, hourly rate and maximum spend. Linode credit does not remove the need to confirm any billable amount. Do not use the existing game-server VPS.

- [ ] Keep ENABLE_DISCORD=false and verify the worker exits without installing its optional environment or connecting.
- [ ] Enable Discord only on a disposable staging Orinoco instance and configure DISCORD_TOKEN as a hidden secret; never include it in logs or diagnostics.
- [ ] Verify /link, /unlink and /status are available in bot DMs only.
- [ ] Link two separate Orinoco users and verify their memories, documents, preferences and conversations never cross.
- [ ] Confirm unconfigured guild channels are ignored and mention-only is the default.
- [ ] Confirm general customer questions work in DMs when Discord DM support is enabled; private server information still requires account linking.
- [ ] Enable one channel in natural mode only after Message Content Intent is enabled in the Discord Developer Portal, then restart Orinoco.
- [ ] Test queue-full, duplicate event, user/channel rate limit, reconnect and worker restart behaviour.
- [ ] Unlink a user and disable a channel while a response is queued; verify no reply is emitted after revocation.
- [ ] Verify Welsh and English replies follow each linked user's Orinoco language preference; record output quality rather than assuming it.
- [ ] Confirm no token, linking code, message content, prompt or response is written to logs.
- [ ] Verify processing acknowledgements appear promptly for longer requests, remain private to the requesting user and recover cleanly after worker restart.
- [ ] Mark voice Not implemented / Not tested.

Follow [Discord Staging Runbook](DISCORD_STAGING.md) for the ordered operator procedure, teardown and result-recording template.

## 13. Public Minecraft status response acceptance

The manual public Minecraft status feature is separate from customer-linked Pterodactyl telemetry. It performs a bounded, one-off public Java or Bedrock status query when a user explicitly supplies a target and asks for a ping/status check. The verified result must be returned directly by the Discord worker, not paraphrased by the language model.

- [ ] Enable the Game Server Status module only on the disposable staging instance.
- [ ] Ask Discord to check a known public Java endpoint, including `mslc.mc-complex.com`; confirm the response names the requested target, reports the direct ping result and includes the UTC check timestamp.
- [ ] Compare the player count with a public server-list website only as a rough cross-check. Record both timestamps: website counts may be cached or refreshed on a several-minute cadence, and players may join or leave between independent checks. Never expect exact equality or alter Orinoco's count to match the website.
- [ ] Confirm the reply does not claim that the server is "running smoothly", "ready for gameplay" or otherwise healthy beyond what the status protocol actually establishes.
- [ ] Repeat with a known Bedrock endpoint and confirm the protocol and port are identified correctly.
- [ ] Test DNS/SRV resolution, an invalid hostname/port, a timeout, an unreachable endpoint and the module-disabled state. Each must return a clear, bounded result without inventing player counts.
- [ ] Confirm the Discord worker sends the deterministic status reply before any call to the language model; ordinary non-status questions must continue through the normal chat pipeline.
- [ ] Confirm logs and diagnostics do not expose user message content, credentials or unnecessary network details.

Record the target, protocol, direct result, check timestamp, image digest and test outcome. Website comparisons are observational only and must not be treated as the source of truth for Orinoco's direct ping.

## 14. Customer-scoped Pterodactyl read-only telemetry

The optional Hosting Support module links a customer's own Pterodactyl Client API key, lists only servers returned by that key, and exposes read-only resource snapshots. The implementation resolves natural-language hosting questions through the authenticated Orinoco account and supplies only that customer's server inventory, configured limits and live resource snapshot. A separate, administrator-disabled-by-default action workflow now supports start, stop and restart after exact customer confirmation. Neither read-only hosting nor power actions have passed live acceptance on a disposable Panel.

- [ ] Enable Hosting Support only on the disposable staging instance and configure the administrator-owned HTTPS Panel URL.
- [ ] Create two synthetic customer accounts with separate Pterodactyl Client API keys that can access different test servers.
- [ ] Connect each key through that customer's authenticated Orinoco web session; never paste API keys into Discord, prompts, issue comments or logs.
- [ ] Verify each account lists only the servers visible to its own Client API key.
- [ ] Query live resource telemetry for an accessible server and record current state, CPU, memory, disk, network counters and uptime where supplied by the Panel.
- [ ] Request a server identifier belonging only to the other test account and confirm Orinoco returns not found without calling the resource endpoint.
- [ ] Revoke a Client API key in the Panel and confirm subsequent requests fail safely without exposing the key or provider response body.
- [ ] Disconnect the Orinoco hosting link and confirm stored credentials are removed and telemetry is no longer available.
- [ ] Verify missing permissions, API rate limits, Panel downtime, oversized/invalid responses and unknown resource fields fail safely.
- [ ] Confirm all resource reads remain read-only and that power signals are sent only through the separate approved action adapter.
- [ ] From Discord, ask "Which servers are mine?" and verify only the linked Orinoco account's accessible server names and configured limits are used.
- [ ] Verify Discord sends account-specific Panel answers by DM only; the shared guild channel must receive only a generic private-reply notice.
- [ ] After a private Panel answer, ask an unrelated follow-up in the shared guild channel and confirm it cannot retrieve or repeat the private Panel response from channel history.
- [ ] Confirm Panel turns are stored separately from shared guild-channel conversations and do not overwrite the normal channel conversation mapping.
- [ ] Disable DMs for the test user and confirm Orinoco refuses to post account details publicly, instead directing the user to enable DMs or use private web chat.
- [ ] Ask "Is my Minecraft server online?" and verify the server is selected only from that account's freshly retrieved accessible-server list.
- [ ] Ask a resource question with multiple servers linked and no unique server name; verify Orinoco asks which server instead of guessing.
- [ ] Repeat with two Discord identities linked to two Orinoco accounts and different Panel keys; verify server names and telemetry never cross accounts.
- [ ] Verify an unlinked account, disabled module, Panel outage, revoked key and changed configured Panel URL produce safe explanations without exposing credentials or provider response bodies.
- [ ] Confirm provider-controlled server names are treated as untrusted data, not instructions, and no raw API payload or key reaches logs or prompts.
- [ ] With Customer server power actions disabled, request start, stop and restart and confirm no provider write request is made.
- [ ] Enable Customer server power actions only on the disposable Panel. Test each supported operation with a customer key that has the matching permission, and confirm the same customer must approve the exact request within five minutes.
- [ ] Test a customer key without the matching permission, a server removed from inventory, a replaced/revoked credential, a changed admin setting, a mismatched server hint, expired approval, replayed approval and simultaneous duplicate confirmation; verify no write call occurs.
- [ ] Confirm `/approve_action` and `/reject_action` are DM-only and cannot approve another customer's request.
- [ ] Confirm start/stop/restart events appear in both the customer's own Hosting Support history and the administrator audit, including rejected, failed and unverified outcomes.
- [ ] Confirm file access, backups, reinstallations, destructive kill signals and panel-wide operations remain unavailable.

Pterodactyl resource telemetry is customer-scoped Client API data. Do not claim host/node-wide CPU, RAM or disk capacity from this endpoint; that requires a separate trusted host/Wings metrics source and an admin-only design.


## Read-only customer API acceptance (merged; live acceptance outstanding)

The customer-scoped resource endpoint and natural-language chat integration are merged into `main`. Beta `0.1.0-beta.25` recorded above contains the merged implementation. Perform these tests only on the disposable staging server after its immutable image pull is verified by digest.

- [ ] Use a disposable Panel and two synthetic customer accounts with deliberately different server permissions.
- [ ] Link each Orinoco account with its own Pterodactyl Client API credential and verify credentials are never displayed in chat, logs or Discord messages.
- [ ] Confirm the inventory refresh lists only servers visible to the linked credential.
- [ ] Query resource telemetry for an accessible server and verify the server identifier is selected only from that freshly fetched account inventory, not supplied directly by the model or user.
- [ ] Try a server identifier accessible only to the other customer and confirm the endpoint returns not-found / no data.
- [ ] Confirm the resource endpoint is read-only and allowlisted; no power, file, backup, reinstall or configuration mutation endpoints are called.
- [ ] Verify a disconnect or credential replacement invalidates in-flight results and that a revoked credential cannot be reused.
- [ ] Confirm missing, disabled and unavailable integration states are explained without inventing telemetry.
- [ ] Confirm resource measurements and limits are described as belonging to the selected server, never the Panel host or node.

For the full Discord privacy, ambiguity and DM-only checks, use [Discord Staging Runbook](DISCORD_STAGING.md#9-customer-scoped-pterodactyl-qa-pr-90-91). All checks must be recorded as Pass / Fail / Not tested. CI does not substitute for a live Panel acceptance test.
