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

The source baseline reviewed for this beta-preparation update is main commit `8956d1f2f45fbc09742b0db79b37825126663b7f`, which includes merged PR #398.

- PR #398 adds correlation IDs and explicit stage/event codes to recoverable Ask Orinoco failures in live status refresh, workload assessment, startup-log inspection and release lookup. Its exact-head Python tests, dependency audits, frontend syntax checks, Python compilation, container build and startup/service smoke test all passed before merge.
- The latest main-branch Python tests and container build/smoke checks for #398's merge commit are running; do not treat the PR checks as a substitute for these post-merge checks.
- PR #395 (durable Discord status subscriptions), #396 (Ask Orinoco support boundaries) and #397 (Discord staff grants/read-only discovery) remain open and unmerged. Their automated checks have passed on their respective PR heads, but disposable live acceptance is still outstanding. #397 must be reconciled with #395 before it can merge because both touch shared database and Discord worker code.
- No beta image has been published from this source baseline. The image publishing workflow is manual: [Publish Orinoco container image](https://github.com/lcswolf/orinoco-ai/actions/workflows/publish-container.yml). After the post-merge main checks pass, publish the **beta** channel from reviewed main, then record and verify the immutable `sha-<commit>` tag and registry digest before installing it on a disposable test instance.
- Do not reuse an older beta tag or digest as proof that it contains the current source. A pull-request container build is not a published image.
- Start beta acceptance with the app-only checks (startup, health/readiness, first-admin setup, web chat, persistence, backup/restore and rollback). Enable Discord only after those pass, using a dedicated test bot and private test guild. Keep customer power actions, staff grants and recurring status subscriptions disabled until their specific acceptance gates pass.

Orinoco remains a staging-preview project, not production-ready. A green CI run does not establish live Panel/Wings, Discord gateway, WHMCS or website acceptance.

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
