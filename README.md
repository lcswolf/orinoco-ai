# Orinoco AI

**A self-hosted, privacy-focused AI assistant powered by local models.**

Orinoco is designed for individuals, communities and hosting teams who want an assistant they can run and manage themselves. It uses Ollama for local language-model inference and a custom web interface built for Orinoco.

> **Project status: active development / staging preview.** The Discord text integration is implemented and a staging-only image has been published. A disposable live deployment and real Discord bot acceptance test are still outstanding. Orinoco is not production-ready.

## What Orinoco provides

- **Private multi-user chat** with account-scoped conversation history.
- **Local AI inference** through Ollama; hosted AI inference APIs are not part of the design.
- **Personal memory controls** so users can review, correct and delete their own saved memories.
- **Private and shared document libraries** with bounded text extraction and keyword retrieval.
- **Optional web research** through an administrator-configured SearXNG service.
- **Welsh and English support**, including per-user reply-language preferences.
- **Administrator controls** for accounts, assistant identity and operational settings.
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
- Standalone Docker: [Docker Compose installation](docs/DOCKER_COMPOSE.md), compose.yaml and .env.example
- Pterodactyl operators: [Pterodactyl Egg notes](docs/PTERODACTYL_EGG.md), [Discord Staging Runbook](docs/DISCORD_STAGING.md) and [Pterodactyl Test Plan](docs/PTERODACTYL_TEST_PLAN.md)
- Discord testing: [Discord Staging Runbook](docs/DISCORD_STAGING.md)
- Developers: [Development Guide](docs/DEVELOPMENT.md) and [Contributing](CONTRIBUTING.md)
- Technical overview: [Architecture](docs/ARCHITECTURE.md)
- Current capabilities and release gates: [Project Status](docs/PROJECT_STATUS.md)

**Important:** setup guides are previews, not production deployment recipes. Do not deploy to a live multi-user service until the release gates in Project Status have been completed.

## Current staging image

The latest recorded Discord staging image was manually published from the merged main commit below. It is a staging image, not a stable release, and publishing it did not deploy it to a server.

- Source commit: 75eadab54fa58aba3d48ad1a1445b748539b2ad2
- Image: ghcr.io/lcswolf/orinoco-ai:staging-discord-75eadab54fa58aba3d48ad1a1445b748539b2ad2
- OCI digest: sha256:ec51b76a3606321568f9389f389a460d975d77b315681d44fed77cb49c512dc8
- [Successful staging publish workflow run](https://github.com/lcswolf/orinoco-ai/actions/runs/46253334044)

Use the exact tag for the disposable test. Do not substitute the stable tag or an older immutable image. Rebuild and record a new tag/digest whenever the tested source changes. Anonymous GHCR pull access and live Pterodactyl installation still need verification.

## Repository map

| Path | Purpose |
| --- | --- |
| orinoco/ | FastAPI application and feature modules |
| orinoco/static/ | Web interface assets |
| docker/ | Container image and supervised startup |
| compose.yaml, .env.example | Standalone Docker Compose template |
| egg/ | Pterodactyl Egg definition |
| tests/ | Automated tests |
| scripts/ | Developer and evaluation utilities |
| docs/ | User, operator, architecture and development documentation |

## Security and privacy

Do not commit passwords, tokens, API keys, private conversations, personal memories, uploaded documents, databases, backups or encryption keys. Keep Ollama, the database and application data private. A hidden Pterodactyl variable is not a secure secret vault: processes inside the container can read environment variables. Protect standalone Docker .env files in the same way.

Read [SECURITY.md](SECURITY.md) before exposing an instance to a network or handling other people's data. Report vulnerabilities privately using GitHub's private vulnerability reporting where available.

## Contributing

Suggestions, bug reports and contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [documentation conventions](docs/README.md#documentation-conventions) before submitting changes.

## Licence

Orinoco AI is released under the MIT Licence. See [LICENSE](LICENSE).
