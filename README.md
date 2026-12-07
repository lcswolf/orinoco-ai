# Orinoco AI

**A self-hosted, privacy-focused AI assistant powered by local models.**

Orinoco is designed for individuals, communities and hosting teams who want an assistant they can run and manage themselves. It uses Ollama for local language-model inference and a custom web interface built for Orinoco.

> **Project status: active development / staging preview.** Main includes the Discord guest Minecraft status, privacy-safe private turns, adaptive CPU tuning, hosting monitoring, private inbox alerts and the latest shared-capacity fixes through PR #187. Discord-first Pterodactyl linking is in draft PR #211 and is not yet merged. The latest main checks passed 886 Python tests, all CodeQL analyses and container build/startup smoke testing. Live disposable Pterodactyl, Discord gateway, WHMCS and website acceptance remain outstanding. Orinoco is not production-ready.

## What Orinoco provides

- **Private multi-user chat** with account-scoped conversation history.
- **Local AI inference** through Ollama; hosted AI inference APIs are not part of the design.
- **Personal memory controls** so users can review, correct and delete their own saved memories.
- **Private and shared document libraries** with bounded text extraction and keyword retrieval.
- **Optional web research** through an administrator-configured SearXNG service.
- **Welsh and English support**, including per-user reply-language preferences.
- **Administrator controls** for accounts, assistant identity, module status and operational diagnostics.
- **Administrator performance monitoring** showing recent Ollama token counts and model-call timings.
- **Optional Discord text integration** with secure account linking, per-channel policies and private conversation continuity.
- **Customer-consented hosting monitoring** with adaptive read-only checks, a shared capacity budget for scheduled/manual refreshes and optional private Orinoco inbox alerts.
- **Flexible deployment:** standalone Docker Compose or Pterodactyl Panel using the same Orinoco image.
- **Encrypted backups and recovery tooling**, with optional S3-compatible off-site uploads.

Discord text code is merged, but it has not yet been accepted against a live Discord gateway and disposable Pterodactyl deployment. The bot is disabled by default. Voice is a separate future milestone and is not implemented. See [Discord Integration](docs/DISCORD_INTEGRATION.md), [Discord Staging Runbook](docs/DISCORD_STAGING.md) and [Project Status](docs/PROJECT_STATUS.md).

## Design principles

1. **Privacy by default:** conversations, memories and private documents belong to individual accounts.
2. **Local inference:** prompts are sent to the local Ollama service, not a third-party AI inference API.
3. **Secure boundaries:** retrieved webpages and documents are untrusted reference material, not instructions.
4. **Modular growth:** optional integrations should not burden installations that do not need them.
5. **Hardware awareness:** resource use must respect the CPU and memory actually available to the container.
6. **Honest status:** documentation distinguishes implemented, automated-test verified, staging-tested and production-verified features.

## Getting started

Start with the [Documentation Index](docs/README.md).

- New users and operators: [User and Setup Guide](docs/USER_GUIDE.md)
- Standalone Docker: [Docker Compose installation](docs/DOCKER_COMPOSE.md), `compose.yaml` and `.env.example`
- Pterodactyl operators: [Pterodactyl Egg notes](docs/PTERODACTYL_EGG.md) and [Pterodactyl Test Plan](docs/PTERODACTYL_TEST_PLAN.md)
- Discord testing: [Discord Staging Runbook](docs/DISCORD_STAGING.md)
- Developers: [Development Guide](docs/DEVELOPMENT.md) and [Contributing](CONTRIBUTING.md)
- Technical overview: [Architecture](docs/ARCHITECTURE.md)
- Current capabilities and release gates: [Project Status](docs/PROJECT_STATUS.md)
- Latest source audit and documentation corrections: [Post-merge audit](docs/POST_MERGE_AUDIT.md)

**Important:** setup guides are previews, not production deployment recipes. Do not deploy to a live multi-user service until the release gates in Project Status have been completed.

## Current build and image status

The latest merged code snapshot is ad89172dde9024be19b1c461625ed73d3866aa51. It includes PRs #174–#187 on top of the existing language, diagnostics, business knowledge, WHMCS, website indexing, Discord and Minecraft integrations.

- PRs #174–#179 add Bedrock metadata sanitisation, public Discord Minecraft checks without account linking, privacy-safe transient turns, persistent adaptive CPU tuning, Admin-stored Discord credential health checks and consistent robots.txt user-agent matching.
- PR #180 consolidates dependency maintenance: Uvicorn 0.54.0, HTTPX 0.29.0, pypdf 7.2.0, aiohttp 3.14.5, pip-audit 2.10.1 and pinned Docker login action v4.8.0; runtime, development and optional Discord locks are hash-verified.
- PR #181 adds bounded Pterodactyl pagination (up to 2,000 servers) and preserves bounded Retry-After values on HTTP 429 responses.
- PR #182 adds explicit, per-server customer monitoring consent, an Admin-owned default-off module switch, customer opt-in/opt-out controls and automatic consent revocation when Panel credentials are replaced or disconnected.
- PR #183 adds the default-off supervised monitoring worker, durable leases, fair customer scheduling, deterministic staggering, incident priority with routine capacity reserved, adaptive cadence, provider-wide rate-limit backoff and scheduler health metrics.
- PR #184 makes scheduled checks and user-triggered resource refreshes share one global capacity budget, applies provider Retry-After backoff to both and uses the Admin-configured interval as the opt-in default.
- PR #185 adds explicit per-server private inbox alert preferences, deduplicated incident/recovery notifications, account-scoped inbox/read routes and a customer-facing alert inbox. Alerts are off by default; no unsolicited Discord DMs are sent.
- PR #186 makes monitoring load calculations respect the actual cgroup/CPU-affinity allocation rather than the host's reported CPU count; it also corrects the schema-v21 architecture reference and retires obsolete staging-image instructions.
- PR #187 ensures user-triggered resource refreshes always use the shared Panel capacity budget and provider backoff, even when proactive monitoring is disabled.
- Main-branch Python tests after PR #187 passed: **886 passed, 6 warnings** ([run 47504921586](https://github.com/lcswolf/orinoco-ai/actions/runs/47504921586)).
- All three CodeQL analyses passed after PR #187 ([run 47504921661](https://github.com/lcswolf/orinoco-ai/actions/runs/47504921661)).
- The container built and the startup/service smoke test passed after PR #187 ([run 47504921578](https://github.com/lcswolf/orinoco-ai/actions/runs/47504921578)).

These are automated CI results, not live acceptance. Hosting monitoring remains disabled by default. Private alerts are delivered to the customer's Orinoco inbox only when explicitly enabled for that server. Optional Discord DM delivery is not implemented. No beta image was published or deployed; verify an immutable registry digest before any staging deployment.

Recent merged follow-up work:
- PR #174 sanitises remote Bedrock/RakNet version metadata.
- PR #175 allows explicit public Discord Minecraft status checks without account linking; customer-owned hosting support remains linked and private.
- PR #176 prevents private Pterodactyl support and one-off Minecraft status turns from being persisted as conversations.
- PR #177 preserves adaptive CPU controller state between short-lived Ollama clients.
- PR #178 makes the watchdog recognise Discord credentials stored through Admin settings.
- PR #179 aligns robots.txt matching with Orinoco's webpage-fetch user-agent.
- PR #180 refreshes dependency minimums, hash locks and the pinned Docker login action.
- PR #181 adds bounded Pterodactyl pagination and rate-limit retry hints.
- PR #182 adds explicit per-server customer monitoring consent and opt-out controls.
- PR #183 adds the adaptive, leased, read-only monitoring worker.
- PR #184 shares the global capacity budget between scheduled and manual checks.
- PR #185 adds private, opt-in in-app incident and recovery alerts.
- There are currently no open pull requests.

Live disposable Pterodactyl/Wings, Discord gateway, WHMCS and website acceptance remain outstanding. Orinoco is not production-ready.

Before live acceptance, deploy only to a separate disposable staging server, verify the immutable image digest and keep Discord disabled during the first web/Panel acceptance pass. See [Project Status](docs/PROJECT_STATUS.md), [Post-merge audit](docs/POST_MERGE_AUDIT.md) and [Discord Staging Runbook](docs/DISCORD_STAGING.md).

## Repository map

| Path | Purpose |
| --- | --- |
| `orinoco/` | FastAPI application and feature modules |
| `orinoco/static/` | Web interface assets |
| `docker/` | Container image and supervised startup |
| `compose.yaml`, `.env.example` | Standalone Docker Compose template |
| `egg/` | Pterodactyl Egg definition |
| `tests/` | Automated tests |
| `scripts/` | Developer and evaluation utilities |
| `docs/` | User, operator, architecture and development documentation |

## Security and privacy

Do not commit passwords, tokens, API keys, private conversations, personal memories, uploaded documents, databases, backups or encryption keys. Keep Ollama, the database and application data private. A hidden Pterodactyl variable is not a secure secret vault: processes inside the container can read environment variables. Protect standalone Docker `.env` files in the same way.

Read [SECURITY.md](SECURITY.md) before exposing an instance to a network or handling other people's data. Report vulnerabilities privately using GitHub's private vulnerability reporting where available.

## Contributing

Suggestions, bug reports and contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [documentation conventions](docs/README.md#documentation-conventions) before submitting changes.

## Licence

Orinoco AI is released under the MIT Licence. See [LICENSE](LICENSE).
