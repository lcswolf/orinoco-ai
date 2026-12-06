# Orinoco AI

**A self-hosted, privacy-focused AI assistant powered by local models.**

Orinoco is designed for individuals, communities and hosting teams who want an assistant they can run and manage themselves. It uses Ollama for local language-model inference and a custom web interface built for Orinoco.

> **Project status: active development / staging preview.** PR #207 is merged on main (`2d942bb8b10b9b49037e2dc3540c851c45000bb6`). It adds private Discord customer support DMs, confirmation-gated Pterodactyl start/stop/restart actions, customer-scoped action history, an administrator audit trail, capability reporting and independently saved integration credentials. The beta image publishing workflow completed successfully for this commit. Live staging acceptance is still outstanding; customer power actions remain disabled by default. Orinoco is not production-ready.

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

Discord text and private support DM code are merged, but live gateway acceptance remains outstanding. General DM support requires the administrator-controlled setting; customer-owned server actions additionally require a linked account, enabled power-action policy, fresh ownership/permission checks and a private one-shot confirmation. The power-action setting is off by default. Voice is a separate future milestone and is not implemented. See [Discord Integration](docs/DISCORD_INTEGRATION.md), [Customer Server Actions](docs/CUSTOMER_ACTIONS.md), [Discord Staging Runbook](docs/DISCORD_STAGING.md) and [Project Status](docs/PROJECT_STATUS.md).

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

The current merged source is commit `2d942bb8b10b9b49037e2dc3540c851c45000bb6` (PR #207).

- PR #207 adds private Discord customer support DMs, an explicit capability registry, administrator Action History with SQLite records and a rotated JSONL audit mirror, per-integration credential save sections, and confirmation-gated Pterodactyl start/stop/restart requests.
- Customer power actions are disabled by default. When enabled in a controlled environment, requests require a linked Discord identity, customer-owned server resolution, current provider permissions, an exact private approval, one-shot approval consumption and post-action verification.
- File edits, plugin installation, arbitrary commands, destructive operations and general server configuration changes are not part of this initial power-action scope.
- The merged-commit automated checks reported Python tests and CodeQL passing; PR #207's consolidated branch validation reported 938 Python tests passing, plus frontend syntax, Python compilation, dependency audits and container build/startup smoke tests.
- Beta publishing workflow [run 47706614327](https://github.com/lcswolf/orinoco-ai/actions/runs/47706614327) completed successfully for `main` at `2d942bb`. The GHCR login, build/publish and published-image reporting steps all succeeded.
- The intended beta image channel is `ghcr.io/lcswolf/orinoco-ai:latest-beta`. Before staging deployment, resolve and record the immutable image digest, verify the image can be pulled, and keep customer power actions disabled.

These are repository and publishing results, not live acceptance. Disposable Pterodactyl/Wings and Discord gateway tests remain outstanding. WHMCS and website acceptance also remain outstanding. Orinoco is not production-ready.

Recent merged work:
- PR #207: private Discord support DMs, capability awareness, independently saved integration credentials, customer server power actions with private confirmation, and customer/admin action audit history.
- PRs #174–#187: Minecraft status hardening, privacy-safe transient requests, adaptive CPU controls, customer-consented read-only hosting monitoring, shared provider capacity/backoff and private in-app alerts.

Before live acceptance, deploy only to a separate disposable staging server. Verify the immutable image digest, database migration and rollback path. Test ordinary DMs, account linking, default-off power-action refusal, approval/rejection/expiry/replay protection, customer isolation and action audit records. See [Project Status](docs/PROJECT_STATUS.md), [Customer Server Actions](docs/CUSTOMER_ACTIONS.md) and [Discord Staging Runbook](docs/DISCORD_STAGING.md).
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
