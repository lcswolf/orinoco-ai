> **Current code baseline (21 December 2026):** `a440be6086f5430b8516803bf2d02da8b7d0b2a6` after PR #461. PR #460 raised the pypdf minimum to 7.4.1; #461 refreshed the runtime and development hash locks to pypdf 7.4.2. Exact-head Tests, Container build/startup smoke and dependency-lock compile/install/audit checks passed on #461. Main also includes documentation-only merges #464 and #465.
>
> **Merged design documentation:** #464 defines adaptive monitoring and diagnostic consent; #465 defines host-worker scheduling and resilience. Both passed exact-head Tests before merge. The post-merge Tests workflow for #465 is running. These documents define requirements and acceptance gates; they do not claim collection orchestration, remote host monitoring or recovery is implemented.
>
> **Open dependency PRs:** #456–#459 remain unmerged. Their original Python tests and container builds passed, but their lock compilation checks were cancelled. Rebase/refresh the lock files and rerun all required checks before merging.
>
> **Adaptive diagnostics (#467):** rebased implementation PR on current main. It adds durable tenant/server-scoped, revocable approvals and authenticated customer/admin routes, but does not activate collection. The Discord flow now has customer-initiated private-DM approve/status/revoke commands, fresh exact-server `is_server_owner` verification, credential revalidation before saving, and matching English/Welsh `/help` entries. Account trust changes and Panel credential rotation revoke outstanding approvals atomically. Exact-head Python Tests (run 50860653321) and Container build/startup smoke (run 50860653258) passed after correcting the help-test fixture to include the three diagnostic commands. A further policy review found and fixed a critical distinction: staff authorisation can no longer stand in for customer consent; it now depends on an active owner grant, is limited to the owner's categories/expiry, and is invalidated when owner consent is replaced or revoked. Before the latest-main sync, exact-head Python Tests (run 50861904177: 1,732 passed) and Container build/startup smoke (run 50861904091) passed after separating customer consent from additional staff authorisation. The PR branch has now been fast-forwarded with latest main (no file overlap); fresh exact-head Tests and Container checks are running (50862960848 and 50862960753). The branch remains a draft: incident-triggered owner DMs, a canonical Panel identity bridge, collector-side revalidation, bounded evidence retention and scheduler integration remain outstanding. Incident-triggered owner approval DMs, canonical cross-surface identity mapping, collector-side revalidation, bounded evidence retention and scheduler integration remain outstanding; see follow-up issue #469. Keep enhanced collection disabled until consent and expiry are checked at both request and collector boundaries.
>
> **Host worker (#468):** rebased combined implementation PR on current main, carrying the Ubuntu local bootstrap, systemd timer, bounded local heartbeat and conservative capacity planner. Exact-head Python Tests (run 50861323327) and Container build/startup smoke (run 50861323090) passed, including new assertions for the unprivileged systemd identity, strict sandboxing, AF_UNIX-only network family and state-directory-only writes. The PR branch has now been fast-forwarded with latest main (no file overlap); fresh exact-head Tests and Container checks are running (50862984890 and 50862985005). Capacity estimates are explicitly limited to live host MemAvailable, CPU and the root filesystem; they do not verify configured Panel allocations or game-storage capacity. Installer symlink checks are included. Disposable Ubuntu 24.04 install/reboot/crash/rollback acceptance remains outstanding. It remains local-only and read-only; remote pairing, diagnostics retrieval and service recovery are not implemented. See follow-up issue #470. Superseded PRs #438 and #440 are closed.
>
> **Release/image boundary:** beta `0.1.0-beta.48` from `c29a9c9d720325506566e71db2af0726d9e58172` is the last published image baseline recorded in this repository. No GHCR digest proving a published image matches current main has been verified. No new image, release or deployment is claimed.
>
> **Automation permission finding:** the dependency-lock workflow successfully compiled/installed/audited all three lock files and pushed `automation/dependency-locks`, but GitHub blocked the built-in Actions token from creating a PR. PR #461 was opened manually and merged after review/checks. The owner can enable “Allow GitHub Actions to create and approve pull requests” in repository Actions settings, or use a dedicated least-privilege GitHub App/PAT secret. The available integration cannot change this repository setting.
>
> **Security boundary:** hash-locked installs and CI dependency audits are in place. Full Dependabot and Code Scanning alert inventories have not been independently verified in this status refresh; passing dependency-audit workflows do not prove there are no outstanding alerts.

# Project Status

**Overall status: active development / community beta.** The immediate engineering focus is integrating consent-gated diagnostics and the host-worker foundation, completing dependency maintenance and keeping documentation aligned with source and published-image evidence. Orinoco is not production-ready.

This page separates confirmed project decisions from implementation work. A planned feature is not considered implemented until code, tests and documentation exist. A green CI build is not proof of a successful registry pull or live deployment.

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
