# Project Status

> **Current repository snapshot (15 December 2026):** main is at `24ae57ec428041a4f2ab9aa207fbff11e68103af` (PR #261). Recent merged work includes SearXNG endpoint failover (#261), verified game FAQ answers and research fallback (#260), configurable Discord long-request reassurance (#259), resource status diagnostics (#258), configuration examples (#257), admin diagnostics navigation (#256), WHMCS catalogue import (#255), Discord duplicate-message regression coverage (#254), and centralised privacy-safe operational event logging (#253). The post-merge **Tests** and **Container build** workflows for this main commit both completed successfully. These CI results do not establish live Panel/Wings or Discord acceptance. The beta publishing workflow is manual (workflow_dispatch); this repository snapshot does not independently verify a beta image publication or its registry digest. Publish from reviewed main, then record and verify the immutable sha-<commit> image tag and digest before staging. Live Discord gateway, disposable Panel/Wings and end-to-end diagnostics acceptance remain outstanding; customer power actions must stay disabled outside disposable testing.

**Overall status: active development / staging preview.** Orinoco includes general Discord support, Discord-native customer Panel linking, customer-scoped hosting support, a narrow confirmation-gated Pterodactyl power-action workflow, and administrator/customer action history. General Discord questions do not require account linking. Personal server information and actions require the customer's own Client API credential and verified account link. WHMCS, public website and live hosting integrations still require disposable staging acceptance. Orinoco is not production-ready.

This page separates confirmed project decisions from implementation work. A planned feature is not considered implemented until code, tests and documentation exist.

## Latest merged work on main (15 December 2026)

- PR #253 centralises safe operational event reporting and structured logging with allowlisted metadata. It does not provide external alert delivery, customer notifications, persistent event history or recovery notifications.
- PR #254 adds regression coverage for duplicate Discord message admission.
- PR #255 adds WHMCS catalogue import from client-area URLs.
- PR #256 separates diagnostics navigation from user management.
- PR #257 adds examples for empty configuration values.
- PR #258 adds resource status meters to administrator diagnostics.
- PR #259 adds configurable English and Welsh Discord reassurance for long-running requests, with a configurable delay and at most one reassurance per request.
- PR #260 adds deterministic, sourced Minecraft Bedrock gamerule answers and routes unknown game configuration questions to research rather than guessing.
- PR #261 adds ordered SearXNG endpoint failover with bounded endpoint cooldowns while preserving single-URL configuration compatibility.

The latest main-commit Python test workflow and container build/smoke workflow both passed. This verifies CI only; it does not replace disposable-host acceptance. See [Discord Staging Runbook](DISCORD_STAGING.md) for the remaining integration checks.

## Implemented in the repository

- Public project repository, technical documentation and a step-by-step preview user/setup guide covering host preparation, Egg installation, configuration, first-admin setup, app usage, backups and troubleshooting.
- Custom responsive Orinoco interface, served directly by FastAPI, with an original Womble-inspired woodland helper mascot, woodland-green/brass accents and UK-friendly copy.
- Owner-only conversation deletion with CSRF protection, explicit confirmation and cascading message removal.
- Bounded login throttling per username and observed client address; forwarded-IP headers are not trusted.
- SQLite database files use owner-only permissions and symbolic-link paths are rejected.
- External search links are revalidated in the browser and filtered server-side to exclude obvious local/private destinations.
- Sign-in, secure signed sessions, CSRF-protected authentication and password changes.
- Administrator account management: create standard users, list users, suspend and reactivate accounts.
- Authenticated chat with local Ollama, saved per-user conversations and conversation switching.
- Single-generation queue, bounded model output and a short conversation context window.
- Per-user personal memories with automatic extraction, review, correction and deletion; automatic extraction can be disabled independently by each user.
- Per-user response voice, tone, answer-detail and automatic-memory opt-out preferences, stored privately and applied to local chat prompts.
- Administrator-managed shared core personality and configurable humour level (default 65%).
- Administrator-managed, model-independent identity profile covering assistant name, creator, organisation, purpose, background, introduction, project URL, personality, humour, warmth, formality, patience, response length, language policy and advanced style guidance. Changes are saved as pending and activated on application startup; identity text is contextual guidance and cannot override protected safety or privacy rules.
- Container-aware resource detection for cgroup v1/v2 CPU and memory limits, process CPU affinity, available memory and usage; Ollama inference thread selection respects detected CPU limits and a bounded `AI_THREADS` administrator override.
- Memory and document reference context is supplied separately from system instructions and treated as untrusted data.
- Private document uploads with per-account storage, bounded text extraction, download and deletion.
- Administrator-managed shared document library, read-only to standard users.
- Supported document formats: TXT, Markdown, PDF, DOCX, XLSX and PPTX, up to 10 MiB per file.
- SQLite FTS5 keyword retrieval from the current user's private documents and authorised shared documents.
- Explicit authenticated web-search workspace and per-message opt-in web search in chat, using an administrator-configured SearXNG endpoint.
- User-triggered public webpage summarisation using local Ollama, with DNS-pinned public-IP resolution, blocked private/local addresses, redirect validation and bounded response sizes.
- Liveness endpoint /healthz and local-model readiness endpoint /readyz.
- Non-root Pterodactyl runtime foundation, pinned Ollama CPU runtime, process supervision and automatic model download; first-run pulls retry transient failures up to three times before failing visibly.
- Preview Pterodactyl 1.x Egg definition for Panel 1.13.0; live import validation remains outstanding.
- Encrypted local backup creation, verification and confirmed restore CLI using AES-256-GCM.
- S3-compatible encrypted backup upload over HTTPS, with remote size, metadata and downloaded-byte SHA-256 verification; restore keeps pre-restore database, document and session-secret recovery copies.
- Optional supervised encrypted backup scheduler (disabled by default), with a configurable schedule, optional verified S3 upload, configurable 1–365 day local retention and persistent failure status.
- Session-secret symlink rejection and restrictive file permissions; safe backup restore recovery-path checks.
- CI dependency vulnerability audit and weekly Dependabot monitoring for Python packages and GitHub Actions. GitHub Actions are pinned to immutable commit SHAs; Python runtime and development dependencies are now compiled into SHA-256 hash-locked requirements files; CI and the Docker image install them with `--require-hashes`.
- Latest dependency refresh (PR #180): declared minimums now align with Uvicorn 0.54.0, HTTPX 0.29.0, pypdf 7.2.0, aiohttp 3.14.5 and pip-audit 2.10.1; both GHCR publishing workflows use the pinned docker/login-action v4.8.0 commit. All three lock files were regenerated and verified on main.
- Pterodactyl Client API inventory (PR #181): server listing follows bounded pagination up to 2,000 servers, fails closed on incomplete or inconsistent page metadata, and exposes a bounded retry delay when the Panel returns HTTP 429. Monitoring remains read-only.
- Customer-consented hosting monitoring (PRs #182–#185): per-server opt-in/opt-out, durable leased scheduling, fair customer rotation, incident priority with routine capacity reserved, adaptive 10–60 minute cadence, Panel-wide Retry-After backoff, worker heartbeat and aggregate Admin status. Scheduled and manual resource checks share one global concurrency budget. Customers can separately enable private Orinoco inbox alerts for incident and recovery transitions; alerts are account-scoped, deduplicated and off by default. Private Discord support DMs are implemented; proactive monitoring alert delivery remains in the Orinoco inbox, and optional Discord alert notifications are not implemented.
- Operator runbook for manual image updates, one-shot backup/restore commands and rollback sequencing; backup-verified update preparation and explicit SQLite migration CLI.
- Panel-first administrator setup and recovery are implemented in `main`: token-gated first-admin creation, expiring one-time recovery with session revocation, and a browser-only backup-key generator. Live Panel/browser acceptance and a backup/restore recovery drill remain outstanding.
- Privacy-safe diagnostics are implemented in `main`: structured redacted logs, bounded rotating storage, admin-only read-only health checks and a downloadable support bundle that excludes prompts, replies, memories, documents, credentials and free-form log messages. Live Panel/browser acceptance remains outstanding.
- Welsh/English support is implemented in `main`: per-user automatic/English/Welsh preference, language-aware prompts, schema migration, UI wiring, Welsh-sensitive-memory checks and a local model evaluation guide. The dependency-free, loopback-only Ollama benchmark runner is available at `scripts/benchmark_languages.py`; the selected local model has not yet been evaluated, so no language-quality claim is made. Voice recognition and speech output remain separate future work.
- Automatic migration recovery: when an existing database migration or its post-migration integrity checks fail, the CLI attempts to restore the verified pre-migration backup; a regression test covers the failure path.
- Automated Python tests, frontend JavaScript syntax validation and dependency vulnerability audit.
- Egg/runtime consistency regression checks: active Egg environment variables must be referenced by runtime code, and install-script persistent paths must match the model and database storage roots.
- Configurable per-user/shared document count and byte quotas, application declared-body limits, and per-user chat submission throttling; reverse-proxy enforcement is documented but not deployed.
- Bounded in-flight chat admission (one active generation plus up to eight additional requests by default); overload is rejected with HTTP 503 instead of accumulating an unbounded queue.
- Configurable per-user personal-memory count cap (100 by default), with atomic quota enforcement and graceful automatic-extraction behaviour when full.
- Network deployment design for Caddy public TLS, Nginx loopback edge limits, HTTPS public-IP access and private Tailscale Serve; Uvicorn forwarded-header trust is disabled by default.

Recent merged PRs #174–#181 add the following safeguards, performance improvements and dependency maintenance:

- PR #174 sanitises remote Bedrock/RakNet version metadata before it can enter an assistant response.
- PR #175 permits explicit public Discord Minecraft status requests without account linking, while preserving linked/private customer hosting support.
- PR #176 disables database conversation persistence for transient private hosting and one-off Minecraft status turns.
- PR #177 shares adaptive CPU controller state across Ollama client lifecycles so pressure samples and hysteresis survive between requests.
- PR #178 includes admin-stored Discord credentials in watchdog expectations and safely handles unavailable credential storage.
- PR #179 uses the Orinoco product token for robots.txt rules, matching the outgoing webpage-fetch identity.

All eight changes are merged. PR #177 passed 859 Python tests and PR #179 passed 858 on their final rebased heads. PR #180 passed 860 tests, dependency-lock compilation/audits, CodeQL and container startup smoke checks. PR #181 passed 864 tests, all CodeQL analyses and container startup smoke checks. The regenerated locks are committed on main. No new beta image or live deployment acceptance is claimed by these merges.

- GPU detection and automatic memory-based model-fit recommendations remain future resource-awareness work. The current implementation detects CPU and memory limits and adapts inference thread selection; it does not automatically select a model or context length based on RAM. Administrator performance history is now implemented: up to 20 process-local model-call measurements are exposed in diagnostics; see [Post-merge audit](POST_MERGE_AUDIT.md).
- The Orinoco-managed automatic backup scheduler is intended to be optional and disabled by default; Pterodactyl's own backup system remains a valid primary backup mechanism.

## Confirmed direction

- Self-hosted assistant named Orinoco.
- Fully custom Orinoco web interface; Open WebUI will not be used as the main frontend.
- Accessible mobile navigation drawer with keyboard focus management, Escape dismissal, inert background and compact narrow-screen topbar; real-device browser checks remain outstanding.
- Local model inference; no external AI inference API is intended.
- Ollama is the inference runtime, currently pinned to version 0.40.18 in the image.
- Initial target is a modest Ubuntu 24.04 LTS VPS.
- Pterodactyl Panel 1.13.0 (stable 1.x release line) is the target deployment manager.
- Stable releases are preferred for updates.
- Supported curated model list: Qwen 2.5 0.5B, 1.5B and 3B, plus Qwen3 4B thinking and Qwen3 4B Instruct; proposed fresh-install default is Qwen3 4B Instruct. Live model acceptance remains outstanding.
- Initial context target is 2048 tokens and one model request at a time.
- Discord text integration is implemented as an optional module; live staging acceptance is the next milestone. Processing acknowledgements are implemented in main and require live gateway acceptance. Voice is not implemented and any future listening must require explicit activation.
- Private chats, memories and documents must be isolated per account.
- Public registration should be disabled by default.

## Not implemented yet

- Remote bucket lifecycle retention and restore-from-remote convenience; automated image switching and a live update/rollback drill (a manual operator runbook and backup-gated migration CLI are implemented).
- Conversation editing, pagination and streaming responses.
- Advanced semantic/vector document search and OCR for scanned PDFs.
- Discord live gateway connection and staging acceptance; voice recognition/output and Discord voice transport. Processing acknowledgements are implemented in main but still need live gateway verification.
- Optional private Discord DM delivery for customers who explicitly link their Discord account and enable that channel; the current supported alert channel is the Orinoco in-app inbox.
- Anonymous GHCR pull verification, live Pterodactyl server startup and node deployment.
- Host-level Caddy/Nginx configuration, firewall rules, certificate issuance/renewal and Tailscale Serve are documented but not applied or tested on the Leaseweb VPS.
- Production security review, MFA, live trusted-proxy configuration, chat retention and multi-worker quota coordination. Panel-triggered password recovery is implemented in `main` but still needs live Panel and browser verification.

## Next implementation sequence

1. Publish a fresh beta from the reviewed current main commit using the manual beta workflow. Record the immutable image tag and registry digest, then verify the digest on a disposable test node before testing. Do not assume a moving tag or an older run represents current main.
2. Complete the disposable diagnostics acceptance in [DISCORD_STAGING.md](DISCORD_STAGING.md): verify admin-only access, support ZIP contents, redaction, log handling, resource meters and recovery evidence. Do not use raw customer logs containing secrets or message content as test evidence.
3. Complete live Discord text acceptance: verify unlinked general questions, public Minecraft how-to, link-required personal hosting requests, linked customer server status, channel allowlists and the configurable reassurance behaviour.
4. Validate the full monitoring workflow on a disposable Panel 1.13.0/Wings instance, including per-server opt-in, fair/adaptive read-only checks, shared capacity, provider backoff and private inbox alerts. Confirm no Panel mutation endpoints are used.
5. Configure and test Business Knowledge on a disposable instance: index the public website, connect a least-privilege WHMCS API identity, verify current products/prices/order links, and test stale-catalogue failure behaviour.
6. Run the documented Welsh/English quality benchmark against the chosen local Ollama model before finalising the default. Track results in [Language Support](LANGUAGE_SUPPORT.md) and [issue #7](https://github.com/lcswolf/orinoco-ai/issues/7).
7. Complete Panel-first management acceptance, including first-admin setup, one-time administrator recovery, browser-only backup-key generation, real-browser secret clearing and a restore/rollback drill.
8. Validate the Pterodactyl Egg, anonymous GHCR pull and container startup on a disposable Panel 1.13.0 server; then test the proxy-to-allocation path.
9. Apply and test the Caddy/Nginx network design on the target VPS, including firewall rules, TLS certificates, edge limits and private Tailscale Serve.
10. Browser-test mobile navigation, narrow-screen layout and account settings on iOS, Android and desktop. Do not begin Discord voice until text integration is accepted.

## Resource assumptions

The previously discussed target VPS has 4 vCPU and 6 GiB RAM. The proposed initial container allowance is approximately 4 GiB RAM, with one model generation at a time. These are planning values, not validated minimum requirements. Automatic memory extraction uses a second local model request after a chat reply, so it increases response time and can be disabled with AUTO_SAVE_MEMORIES=false.

## Release policy

The intended update channel is stable. Releases should be versioned, documented and tested. Database migrations must be backed up and have a documented recovery path.

## Next deployment-readiness gate

The disposable Discord test runbook is [DISCORD_STAGING.md](DISCORD_STAGING.md), and broader Panel deployment checks are in [PTERODACTYL_TEST_PLAN.md](PTERODACTYL_TEST_PLAN.md). The project owner has previously imported the Egg through the mobile Panel UI. Current merged CI checks are green, but the latest integration commits have not been deployed or live-accepted. Anonymous GHCR pull verification, live Panel/Wings startup, WHMCS and website setup, Discord gateway acceptance, and customer-owned Java/Bedrock endpoint approval tests remain outstanding. Python runtime and development dependencies are hash-locked; continue to require clean hash-required installs, vulnerability audit, Python tests, CodeQL and container smoke checks on every change.
