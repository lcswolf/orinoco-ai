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
- Team workflow and continuity note: [Working Method and Handoff](docs/WORKING_METHOD.md)
- Latest source audit and documentation corrections: [Post-merge audit](docs/POST_MERGE_AUDIT.md)

**Important:** setup guides are previews, not production deployment recipes. Do not deploy to a live multi-user service until the release gates in Project Status have been completed.

## Current build and image status

The current community-test baseline is beta `0.1.0-beta.48`, built from main commit `c29a9c9d720325506566e71db2af0726d9e58172`.

- The beta image was published successfully to GHCR as `ghcr.io/lcswolf/orinoco-ai:latest-beta`, with immutable source tag `ghcr.io/lcswolf/orinoco-ai:sha-c29a9c9d720325506566e71db2af0726d9e58172`.
- PR #398's support-failure correlation improvements and PR #399's beta-readiness documentation are merged. Main-branch tests and CodeQL checks for the current source baseline passed.
- Real beta use has now exposed a shared local-inference timeout: a short Discord request failed at the 90-second quick-effort limit, and web chat showed HTTP 500 at approximately the same point. The support bundle reports about 94.5 seconds average reply time across 20 samples (about 7.12 tokens/second).
- PR #400 is merged: the quick-effort timeout is now 150 seconds while the 192-token output cap is unchanged. This addresses premature timeout at observed beta latency; it does not increase model speed. Retest both Discord and web chat, and investigate the HTTP 500 versus expected timeout response mapping.
- Use the published beta as a learning baseline rather than waiting for every planned feature. Fix demonstrated defects, keep security/privacy/tenant boundaries non-negotiable, and ship another beta when focused checks pass.
- The manual [image publishing workflow](https://github.com/lcswolf/orinoco-ai/actions/workflows/publish-container.yml) publishes beta images from reviewed main. Verify the immutable `sha-<commit>` tag and registry digest before installation; a PR container build is not a published image.
- Test the core app first, then Discord with a dedicated bot/private guild. Keep customer power actions, staff grants and recurring status subscriptions disabled until their own safety and live acceptance gates pass.

Orinoco is an active staging beta, not production-ready. Automated checks and real-world beta feedback are complementary; neither substitutes for the other. See [Working Method and Handoff](docs/WORKING_METHOD.md) for the project's operating approach and current handoff. This note must be refreshed after every meaningful beta, merge or test finding, and checked at the start of each development session.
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
