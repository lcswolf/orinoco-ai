# Orinoco AI

**A self-hosted, privacy-focused AI assistant powered by local models.**

Orinoco is designed for individuals, communities and hosting teams who want an assistant they can run and manage themselves. It uses Ollama for local language-model inference and a custom web interface built for Orinoco.

> **Project status: active development / staging preview.** The main branch includes the Discord guest Minecraft status, private-turn persistence, adaptive CPU tuning, Discord watchdog and website crawler fixes through PR #179. The latest PR validation runs passed Python tests, CodeQL, dependency audits and container build/startup smoke checks. Live disposable Pterodactyl, Discord gateway, WHMCS and website acceptance remain outstanding. Orinoco is not production-ready.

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

The latest source snapshot is `b6d76ccc841ebfcd492979335432db22ca8c2a35`. It includes PRs #174–#181 on top of the existing language, diagnostics, business knowledge, WHMCS, website indexing, Discord and Minecraft integrations.

- PRs #174–#179 add Bedrock metadata sanitisation, public Discord Minecraft checks without account linking, privacy-safe transient turns, persistent adaptive CPU tuning, admin-token-aware Discord health checks and consistent robots.txt user-agent matching.
- PR #180 consolidates six stale Dependabot updates: Uvicorn 0.54.0, HTTPX 0.29.0, pypdf 7.2.0, aiohttp 3.14.5, pip-audit 2.10.1 and the pinned Docker login action v4.8.0.
- PR #181 follows all supported Pterodactyl Client API server-list pages (bounded to 2,000 servers), rejects incomplete/inconsistent pagination, sanitises numeric limits, and preserves a bounded `Retry-After` delay from HTTP 429 responses for the future monitoring scheduler.
- The regenerated runtime, development and optional Discord lock files passed hash-required installation and vulnerability audits ([lock workflow 47464567056](https://github.com/lcswolf/orinoco-ai/actions/runs/47464567056)).
- Main-branch Python tests after PR #181 passed: **864 passed, 6 warnings** ([run 47465845284](https://github.com/lcswolf/orinoco-ai/actions/runs/47465845284)).
- All three CodeQL analyses passed on the merged PR head ([run 47465578553](https://github.com/lcswolf/orinoco-ai/actions/runs/47465578553)).
- The container built and the startup/service smoke test passed on the final PR #181 head ([run 47465578554](https://github.com/lcswolf/orinoco-ai/actions/runs/47465578554)).

These are automated CI results, not live acceptance. No new beta image was published or deployed. Verify the registry digest before any staging deployment.

Recent merged follow-up work:
- PR #174 sanitises remote Bedrock/RakNet version metadata.
- PR #175 allows explicit public Discord Minecraft status checks without forcing account linking; customer-owned hosting support remains linked and private.
- PR #176 prevents private Pterodactyl support and one-off Minecraft status turns from being persisted as chat conversations.
- PR #177 preserves adaptive CPU controller state between short-lived Ollama clients.
- PR #178 makes the watchdog recognise Discord credentials configured through Orinoco Admin and safely handles unavailable credential storage.
- PR #179 aligns robots.txt matching with Orinoco's actual webpage-fetch user-agent.
- PR #180 refreshes declared dependency minimums, regenerates hash-locked dependencies and updates the pinned Docker login action.
- PR #181 adds bounded Pterodactyl server pagination and preserves rate-limit retry hints for future fleet monitoring.
- The six superseded Dependabot PRs (#81–#86) are closed; there are no open pull requests at this snapshot.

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
