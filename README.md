# Orinoco AI

**A self-hosted, privacy-focused AI assistant powered by local models.**

Orinoco is designed for individuals, communities and hosting teams who want an assistant they can run and manage themselves. It uses Ollama for local language-model inference and a custom web interface built for Orinoco.

> **Project status: active development / staging preview.** The core application and optional Discord text worker are implemented, and the merged main branch has passed its Python test workflow. The main-branch container build and startup smoke test has now passed. Live disposable Pterodactyl and Discord acceptance remain outstanding. Orinoco is not production-ready.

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

The latest `main` source commit is `3db3e507bd2ae2fac68347c928f9d4c27f724800`. Its Python tests passed in [workflow 46618110653](https://github.com/lcswolf/orinoco-ai/actions/runs/46618110653), and its container build passed in [workflow 46618110649](https://github.com/lcswolf/orinoco-ai/actions/runs/46618110649). The active integration branch `feat/separate-memory-and-settings-pages` is at `cb86ef4a4a855aadc0fc1125dd3fe8e35f926bdc`; its tests and container build also passed ([tests 46700280582](https://github.com/lcswolf/orinoco-ai/actions/runs/46700280582), [build 46700280667](https://github.com/lcswolf/orinoco-ai/actions/runs/46700280667)).

The latest published beta candidate was built from feature-branch source commit `688212da27732228dff8b0aac4794c51fe1a7cbf`: `ghcr.io/lcswolf/orinoco-ai:latest-beta`, `ghcr.io/lcswolf/orinoco-ai:beta` and immutable tag `ghcr.io/lcswolf/orinoco-ai:sha-688212da27732228dff8b0aac4794c51fe1a7cbf`, OCI digest `sha256:61d363551d64e5cac6b7df503bde43d504eba2e28337aa85182e7a6f628068e9` ([publication workflow 46699767870](https://github.com/lcswolf/orinoco-ai/actions/runs/46699767870)). Publication succeeded, but anonymous GHCR pull access and live Pterodactyl/Wings acceptance have not yet been verified. The image includes the code at that commit, but not later documentation-only commits. Do not treat publication as deployment or production acceptance. The feature-branch image is the current candidate for the next disposable Pterodactyl test. Verify that the node can pull it before creating the test server.

Before live acceptance, verify anonymous GHCR pull access and deploy only to a separate disposable staging server. Keep Discord disabled for the first web/Panel acceptance pass. See [Post-merge audit](docs/POST_MERGE_AUDIT.md) and [Discord Staging Runbook](docs/DISCORD_STAGING.md).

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
