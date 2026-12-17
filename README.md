# Orinoco AI

**A self-hosted, privacy-focused AI assistant powered by local models.**

Orinoco is designed for individuals, communities and hosting teams who want an assistant they can run and manage themselves. It uses Ollama for local language-model inference and a custom web interface built for Orinoco.

> **Project status: active development / staging preview.** Main includes Discord-native Cymru Hosting Game Panel account linking, customer-scoped server support, confirmation-gated server actions, action audit history, persistent credential encryption setup, the batched integration-credential status fix and the Discord runtime-status/promotion fix. Automated checks are green; live Discord gateway and disposable Panel/Wings acceptance remain outstanding. Orinoco is not production-ready.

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

Discord text and Discord-native Game Panel linking are implemented, but live gateway and disposable Panel/Wings acceptance remain outstanding. General questions do not require linking; customer-specific hosting support does. Customer power actions remain disabled by default. Voice is not implemented. See [Discord Integration](docs/DISCORD_INTEGRATION.md), [Discord Pterodactyl Linking](docs/DISCORD_PTERODACTYL_LINKING.md), [Discord Staging Runbook](docs/DISCORD_STAGING.md) and [Project Status](docs/PROJECT_STATUS.md).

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

The current merged source on `main` is commit `c508363332dcf41b0830d523940ac79bff5f6cfe` (PR #225).

- PR #211 added Discord-native Cymru Hosting Game Panel account linking. Customers use `/link` in a private DM and submit their Panel username and their own Client API key in a Discord modal. The operator Application API key is used only for a fixed identity cross-check.
- PR #217 added Admin UI setup for persistent credential encryption, including safe migration of an existing key without rotating it.
- PR #218 fixed integration credential status loading with one batched database read and a bounded browser timeout.
- PR #221 added owner-confirmed sharing of a minimal server-name list to a Discord guild channel. Sharing is private-preview-first and requires an explicit owner confirmation.
- PR #222 fixed Orinoco runtime-health replies and suppressed unsolicited promotional fallback behaviour. It is merged into `main`.
- PR #222 and PR #224 each passed Python tests, all three CodeQL analyses and container build/startup smoke checks before merging. PR #224's Python suite reported 969 passed and 6 warnings. PR #223 refreshed the repository documentation; PR #225 corrected the manual staging-image tag and OCI description. All five PR checks on #225 passed.
- The latest published beta is still based on `046409ff5d753678a85c64e8ba7734572bf40b51`, immutable tag `ghcr.io/lcswolf/orinoco-ai:sha-046409ff5d753678a85c64e8ba7734572bf40b51`, digest `sha256:0c536b8ad20fb0627b1b41200f5b027a9484dcb6bf567dac73ecc59b2ee7f883`. It does not include PRs #222 or #224. Publishing a new beta remains a separate manual workflow and has not been run for `c508363`. The post-merge checks for `c508363` are running.
- PR #224 added safe diagnostics for invalid or mismatched credential-encryption keys. It does not rotate, replace or expose keys; it is merged into `main`.
- Live disposable Pterodactyl/Wings, Discord gateway, WHMCS and website acceptance remain outstanding. Customer power actions remain disabled until the staging gate passes.

Orinoco remains a staging-preview project, not production-ready.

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
