> **Current source baseline (19 December 2026):** main is `ae40bb62900a4dd999bc364d56f33f6c9740fa26`. PRs #404 and #405 are merged. The post-merge Python Tests workflow passed with **1,630 tests**; a matching container build is not yet verified.
>
> **Beta status:** publish run #49 succeeded from older source `a1e112cb40eff1177ebdeaad2dcba62e8a55e1a1`. It predates #404/#405 and must not be treated as the current tester build. A fresh beta is still required after the candidate is reconciled and its full checks/container smoke pass.
>
> **Open engineering work:** #395 status subscriptions, #396 Ask Orinoco support boundaries, and #397 staff grants/read-only discovery remain open and are behind current main. #396 has conflicts; #395/#397 overlap in database and Discord worker code. Reconcile these deliberately, retaining the new functionality for beta testers with clear experimental labels/settings. Enablement in the isolated beta environment is expected; production remains out of scope.
>
> **Beta approach:** include experimental features in beta, mark them clearly in the admin UI, and let the owner deliberately enable them on disposable test infrastructure. Do not hold the entire beta for production readiness.
>
> **Current source baseline (19 December 2026):** main includes PR #404, merged as `cbea5bb98b3f52259fb9e4cc8e401febade483d1`. It expands deterministic customer server-status intent matching to common phrases such as “up”, “working”, “alive” and “reachable”. Tests and Container build passed on PR head `e1ef1174c6e1ca1e3ee4aa2bf806332a0031d86a`.
>
> **Beta publication:** GitHub Actions publish run #49 was manually dispatched from source commit `a1e112cb40eff1177ebdeaad2dcba62e8a55e1a1` and was still in progress at the latest handoff. It predates PR #404, so the resulting image will not contain that change. Record the final version, immutable tag and registry digest only after successful completion.
>
> **Open PRs:** #395 durable Discord status subscriptions, #396 Ask Orinoco support boundaries, and #397 Discord staff grants/read-only discovery remain unmerged. Their previous Tests and Container build workflows passed on their recorded heads, but all three are based on older main and need reconciliation. #395 and #397 overlap in database/worker code; #396 must preserve newer Ask Orinoco changes. Disposable live acceptance remains outstanding, so optional subscriptions and staff grants stay disabled.
>
> **Next actions:** verify beta run #49 and record its digest; rebase/reconcile #395–#397 one at a time against current main; rerun exact-head checks; do not merge privileged/optional features before their dedicated disposable live acceptance. Keep core beta testing independent of these tracks.

# Project Status

> **Source baseline reviewed (19 December 2026):** main commit `8956d1f2f45fbc09742b0db79b37825126663b7f` includes merged PR #398. That PR adds correlation IDs and explicit stage/event codes to recoverable Ask Orinoco support failures. Its exact-head Python tests, dependency audits, frontend syntax checks, Python compilation, container build and startup/service smoke test passed. Post-merge main-branch Tests and Container build workflows are still running at the time of this update. No beta image has been published from this source baseline.
>
> **Next milestone: deployable beta.** Once post-merge checks pass, publish the beta image from reviewed main using the manual [image publishing workflow](https://github.com/lcswolf/orinoco-ai/actions/workflows/publish-container.yml). Record the immutable source-SHA tag and registry digest, then verify that exact image on a disposable instance. Begin with app-only acceptance before enabling Discord. This is a staging beta, not a production release.
>
> **Open feature work:** #395 durable Discord status subscriptions, #396 Ask Orinoco support boundaries, and #397 Discord staff grants/read-only discovery remain unmerged. Their automated PR checks passed on their respective heads, but live disposable acceptance remains outstanding. #397 must be reconciled with #395 before merge because they overlap in shared database and Discord worker code. Keep optional/privileged features disabled until their individual acceptance checks pass.

> **Current beta baseline (19 December 2026):** beta `0.1.0-beta.48` is published from main commit `c29a9c9d720325506566e71db2af0726d9e58172`. The immutable source-SHA image tag and registry digest were verified during publishing. Main tests and CodeQL checks passed.
>
> **Evidence from real beta use:** the 19 December support bundle and screenshots show web chat and Discord both failing on local Ollama inference. The short Discord request hit `llm.request_failed`, `error_code=timeout`, `failure_stage=transport`; web chat returned HTTP 500 after roughly 90 seconds. The bundle reports approximately 94.5 seconds average reply time across 20 samples (about 7.12 tokens/second).
>
> **Current fix:** PR #400 raises the quick-effort inference timeout from 90 to 150 seconds while retaining the 192-token output cap. Its Python tests and container build passed; the PR is open and not yet merged. Investigate why web chat returned HTTP 500 rather than the expected service-unavailable response.
>
> **Working principle:** do not wait for theoretical perfection. When a coherent build has passed focused automated checks, publish a beta and test it with real users. Use support bundles, correlation IDs and reproducible reports to drive the next fixes. Keep privacy, tenant isolation, permissions, secret handling and rollback safeguards non-negotiable. See [Working Method and Handoff](WORKING_METHOD.md) for the durable project handoff. **Maintenance reminder:** read this handoff at the start of every development session and update it after each meaningful merge, beta publication or real-world test finding.
>
> **Other open work:** #395 durable Discord status subscriptions, #396 Ask Orinoco support boundaries and #397 Discord staff grants/read-only discovery remain separate feature tracks. Do not let these block core beta learning; keep privileged/optional functionality disabled until its specific disposable live acceptance passes.
>
**Overall status: active development / community beta.** The immediate objective is to learn from real use of the published beta, fix evidenced issues quickly and publish focused follow-up betas. This does not waive tenant-isolation, permission, privacy or rollback checks for privileged features. Orinoco is not production-ready.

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
