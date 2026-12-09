# Pterodactyl Egg (Panel 1.x / 1.13.0)

For the full installation, configuration and user walkthrough, see the [User and Setup Guide](USER_GUIDE.md).

**Panel version note:** this repository's current test baseline is Panel 1.13.0. That is a compatibility target, not a claim that it is the latest upstream 1.x release. The [official Pterodactyl documentation](https://docs.pterodactyl.io/) currently identifies 1.x as the stable release line and 2.0 as open beta. Before production, validate the Egg against the latest stable 1.x version on a disposable node; do not assume 1.13.0 testing proves compatibility with later versions, and do not use the 2.0 beta for production. The [Panel-first Management requirements](PANEL_MANAGEMENT.md) define the operational target and outstanding work.

**Status: staging preview.** The project owner has successfully imported this Egg through the Panel mobile interface. It has not yet been exercised through a live server startup, model initialisation, persistence or recovery test. Use it only for the isolated test described in [Discord Staging Runbook](DISCORD_STAGING.md) and [Pterodactyl Test Plan](PTERODACTYL_TEST_PLAN.md); do not treat it as production-ready.

## Files

- `egg/egg-orinoco.json` — importable PTDL_v1 Egg definition.
- `docker/Dockerfile` — custom runtime image, including the pinned Ollama release.
- `docker/supervisord.conf` — supervises the web app, Ollama, first-run model download and daily backup scheduler.
- `docker/ollama-start.sh` — starts Ollama bound only to loopback.
- `docker/model-init.sh` — downloads the selected model into persistent server storage when enabled.
- `docker/web-start.sh` — starts the web app on the primary Pterodactyl allocation.
- `orinoco/backups.py` — encrypted backup, restore and S3-compatible upload commands.

The Egg offers two moving image channels: `ghcr.io/lcswolf/orinoco-ai:latest-stable` for approved releases and `ghcr.io/lcswolf/orinoco-ai:latest-beta` for test builds. Stable is listed first and is the recommended choice. Choose the channel once in the server's Startup settings; after that, new images are published under the same tag, so there is no need to edit the Docker image field for every release. The separate staging workflow still publishes a commit-specific tag for isolated PR testing. See [Updating and Rollback](UPDATING.md) for publishing, applying updates, backup and rollback steps.

## Runtime layout

Supervisor runs Ollama on `127.0.0.1:11434`, first-run model initialisation and the Orinoco web app on the assigned Pterodactyl allocation. The Ollama API is not exposed as a public allocation. Model files, the SQLite database, session secret, uploaded documents and extracted document index live in persistent server storage under `/home/container/data`.

The image pins Ollama 0.40.18, disables Ollama cloud features and limits model concurrency to one. The web app uses secure signed sessions, CSRF-protected authentication, per-user chat/memory/document isolation and administrator-managed accounts. **Panel-first status:** a token-gated first-run administrator setup page and API are implemented in main. They use a hidden Egg variable, CSRF protection, constant-time token comparison, attempt throttling, a 30-minute validity window after application start and an atomic one-time database guard. Python CI [#1022](https://github.com/lcswolf/orinoco-ai/actions/runs/45707665093) passed (259 tests), and container build/smoke [#429](https://github.com/lcswolf/orinoco-ai/actions/runs/45707665035) passed. Panel-triggered administrator recovery is also implemented in main: its token expires 30 minutes after startup, a consumed token fingerprint is stored durably, and password reset revokes existing sessions. Live Panel and browser verification remain outstanding, so Panel-first management is not yet complete. See [Panel-first Management](PANEL_MANAGEMENT.md).

All routine application settings—including model selection and download, context length, CPU policy, module switches, integration endpoints, backups, memory/document quotas, request limits, chat and Discord queue/rate/acknowledgement controls, cookies and trusted proxies—are configured in Orinoco Admin. Corresponding Egg variables remain hidden, non-editable compatibility fallbacks. No routine application setting should be configured through Pterodactyl Startup; use the Panel for deployment, image channel, resource limits, console access and restarts. Model concurrency is currently fixed at one.

## Current capabilities

- Custom responsive Orinoco interface and sign-in.
- Local Ollama chat with private per-user conversation history.
- Argon2 accounts, administrator user management, password changes, a token-gated first-run web bootstrap and one-time Panel-triggered administrator recovery (live verification pending). The offline TTY-only reset command remains available as an emergency fallback.
- Per-user automatic memories with review/edit/delete controls.
- Private and shared document libraries for TXT, Markdown, PDF, DOCX, XLSX and PPTX, with bounded extraction and FTS5 keyword retrieval.
- Explicit web-search workspace and per-message opt-in chat search using a configured SearXNG service.
- Encrypted local backup creation, verification and confirmed restore.
- S3-compatible off-site upload with remote object byte verification.
- Liveness endpoint `/healthz` and model readiness endpoint `/readyz`.

User-triggered public webpage fetching and local summarisation are implemented with DNS-pinned public-IP resolution and redirect checks. Discord text integration is implemented in main; live gateway acceptance remains outstanding. Voice is not implemented. The SearXNG feature requires the administrator to configure `SEARXNG_URL` and enable `ENABLE_WEB_SEARCH`. Search queries are sent to that configured service and its upstream providers. The chat search toggle is off by default for each message.

## Egg variables and security

The Egg retains hidden variables for deployment wiring, the master encryption key and migration fallbacks. Routine configuration—including the selected local model, automatic model download, model context, CPU policy, automatic memory saving, optional modules, integration endpoints, backup schedule/retention, capacity limits and security settings—is managed in Orinoco Admin. Integration credentials (backup encryption key, S3 access keys and Pastebin API key) are entered in **Settings → Integration credentials** and encrypted in SQLite. The master credential-encryption key is generated from Admin → Integration credentials and stored as a private file beside the persistent SQLite database. It is never returned by the API. Back up the complete Orinoco data directory securely; losing the key file makes stored credentials unreadable. Legacy `ORINOCO_HOSTING_ENCRYPTION_KEY` deployments remain supported and are migrated unchanged when the Admin UI setup action is used. Legacy hidden Egg variables remain as fallbacks for existing installations. No routine application variable is visible or editable in Pterodactyl Startup. Pterodactyl scheduled backups can be used as the primary backup system; Orinoco automatic backups are disabled by default. Manual encrypted backup/verify/restore commands remain available. The backup key is generated in the browser and must also be copied to a password manager outside the VPS. The `SEARXNG_URL` endpoint remains hidden and administrator-only because it controls an outbound network destination. The backup scheduler reports failures in the Pterodactyl console and writes non-secret operational status to `/home/container/data/backups/.scheduler-status.json`. Configure a private bucket and dedicated restricted credentials; all S3 endpoints must use HTTPS. Remote object retention still needs a bucket lifecycle policy.

Secure session cookies default to enabled and are configured in Orinoco Settings → Privacy & security. Keep this enabled for HTTPS deployments. Disable it only on an isolated staging server accessed directly over plain HTTP, because browsers do not send Secure session cookies over ordinary HTTP. Never disable it on a public production deployment. Changes require an Orinoco restart through Pterodactyl.

The optional Discord text worker is enabled by the Orinoco administrator setting **Modules → Discord text** (off by default). Administrators can save or replace the bot token in **Settings → Discord channel access → Bot connection**. Orinoco encrypts the token at rest and exposes only whether a credential is configured; the token is write-only and is never returned by the API. The encryption key is the hidden deployment secret `ORINOCO_HOSTING_ENCRYPTION_KEY`, which must be configured before saving a token. Keep a secure off-server copy of this key: losing it makes stored credentials undecryptable. The hidden `DISCORD_TOKEN` Egg variable remains as a backwards-compatible fallback for existing installations; a saved Orinoco credential takes precedence. Removing the saved credential falls back to that legacy variable if it is populated. Credential changes require an Orinoco restart through Pterodactyl. Enable Discord only for a dedicated staging bot after app-only checks pass; follow [Discord Staging Runbook](DISCORD_STAGING.md). Never commit tokens or private data. `ENABLE_VOICE` is reserved and does not enable a working voice feature.

## Import steps (only after the image is published)

1. In the Panel, open **Admin → Nests**.
2. Create a dedicated Nest named **Orinoco AI**.
3. Choose **Import Egg** and select `egg/egg-orinoco.json`.
4. Add the tag `ai-assistant` if desired.
5. Do not create a server from this Egg until the image is published and the image pull/start test has passed.

The Egg uses `meta.version: PTDL_v1` for Panel 1.x compatibility. Tags are separate Panel objects and are not part of the Egg JSON.

## Reverse proxy and access paths

The Egg/container web process listens on its assigned Pterodactyl allocation. In the planned host topology, Caddy terminates public HTTPS and proxies to a loopback-only Nginx edge listener, which applies request-size and per-client rate/connection limits before proxying to that allocation. Do not expose the allocation directly to the internet. Ollama remains loopback-only inside the container.

The intended public URLs are the configured HTTPS subdomain and `https://PUBLIC_IPV4:8443/`. Private access uses Tailscale Serve on HTTPS port 8444 and is restricted by tailnet access-control policy; do not use Funnel. See [Network Deployment](NETWORK_DEPLOYMENT.md) for the Caddy/Nginx templates, firewall boundaries and live verification checklist.

The container explicitly starts Uvicorn with `--no-proxy-headers`. Do not enable forwarded-header trust or use a wildcard trusted-proxy list. If forwarded headers are ever required, first measure the proxy peer address from inside the container and allow-list only that exact peer/subnet.

## Resource and network notes

Use one assigned allocation for the web interface. Ollama and the SQLite database must remain internal. The earlier plan to allow around 4 GiB RAM to the container is a planning value, not a validated minimum. Measure memory use after the first real model test. The 3B model is experimental on the proposed 6 GiB VPS.

## Important security note

The session-signing secret, database, uploaded documents and extracted text are private persistent data and must be included in encrypted off-server backups. Never expose the `data` directory through the web server.
