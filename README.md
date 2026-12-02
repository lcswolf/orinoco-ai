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

The current `main` commit is `3af8f6c1a51ccae57c4d455faa9053cda7faab3d` (2 December 2026), including PR #117 Welsh language detection, PR #118 privacy-safe inference diagnostics, PR #119 Pastebin diagnostics sharing, and PRs #121–#122 branch-audit documentation. Main Python tests passed ([run 46850717109](https://github.com/lcswolf/orinoco-ai/actions/runs/46850717109)) and all three CodeQL analyses passed ([run 46850716339](https://github.com/lcswolf/orinoco-ai/actions/runs/46850716339)). The container build passed on the immediately preceding code commit `ddf28e902069342ed0ae8f5bbf89a15fdc2c5de8` ([run 46840064290](https://github.com/lcswolf/orinoco-ai/actions/runs/46840064290)); PRs #121 and #122 changed documentation only.

The latest published beta image remains based on PR #116 source commit `3e4ad82ea97d06181d4fa68c120c4da368300440`, digest `sha256:3a011fbdd3506735214e7d9d562f8b6a31db66425268ab923b54ad611206d290`. It does **not** include PR #118, #117 or #119. A successful main-branch merge/build does not automatically publish or deploy a new beta image; beta publication is a separate manual workflow.

Current follow-up work:
- PR #119 optional preview-first Pastebin diagnostics sharing is **merged**. Its latest reviewed head passed 681 Python tests, CodeQL and the container build/smoke test. The report is explicitly previewed and signed for the administrator before publishing; the feature is in source, not the published beta.
- PR #117 conservative Welsh language detection is **merged**. The explicit Cymraeg request, Welsh-name/diacritic regression cases and long-whitespace regex-safety test pass; CodeQL and container checks passed.
- PRs #121 and #122 branch-audit documentation are **merged**. The refreshed cleanup snapshot lists 90 exact merged-PR branch refs and two additional ancestor candidates; no branch refs were deleted. Six Dependabot PRs remain open.
- Live disposable Pterodactyl/Wings and Discord gateway acceptance remain outstanding. Orinoco is not production-ready.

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
