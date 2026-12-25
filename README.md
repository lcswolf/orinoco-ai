# Orinoco AI

**A self-hosted, privacy-focused AI assistant powered by local models.**

Orinoco is designed for individuals, communities and hosting teams who want an assistant they can run and manage themselves. It uses Ollama for local language-model inference and a custom web interface built for Orinoco.

> **Project status: active development / staging preview.** Main includes Discord-native Cymru Hosting Game Panel account linking, customer-scoped server support, confirmation-gated server actions, action audit history, persistent credential encryption setup, and the merged diagnostic-consent and verified Panel-owner identity foundations (#467 and #471). Enhanced collection remains disabled pending the complete owner-request, collector-boundary and evidence-retention workflow. Live Discord gateway and disposable Panel/Wings acceptance remain outstanding. Orinoco is not production-ready.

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
- **Customer-opt-in baseline hosting monitoring** with read-only checks, a shared capacity budget for scheduled/manual refreshes and optional private Orinoco inbox alerts. Enhanced diagnostics remain disabled until the consent and collector workflow is complete.
- **Flexible deployment:** standalone Docker Compose or Pterodactyl Panel using the same Orinoco image.
- **Encrypted backups and recovery tooling**, with optional S3-compatible off-site uploads.



The diagnostic consent primitives (#467) and verified cross-surface Game Panel owner identity bridge (#471) are merged foundations, not an active enhanced-diagnostics collector. The complete incident-triggered private owner request, collector-time enforcement, bounded evidence retention and fair scheduling workflow remains tracked in [#469](https://github.com/lcswolf/orinoco-ai/issues/469); enhanced collection stays disabled until it passes. PR [#472](https://github.com/lcswolf/orinoco-ai/pull/472) adds the local Ubuntu 24.04 Host Worker and advisory capacity estimates. The worker is a separate component with an independent versioned package workflow. Pull-request packaging has read-only repository permissions; a separate tag-only job alone receives release-write permission. The admin UI includes the Prepared → Installed → Paired → Verified lifecycle and a version-pinned, checksum-verified installer generator, which remains disabled until the exact release digest is configured. Remote pairing, certificates/mTLS, staff authorisation and authenticated fleet heartbeats remain unimplemented under [#470](https://github.com/lcswolf/orinoco-ai/issues/470).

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

**Current main baseline:** `b7010040cadf46e642ce6bc1762f3980b010051e`, after PR #480 merged. The main Python test and container build workflows passed on that baseline.

- PR #481 game-availability discovery has passed exact-head Python tests and container build and is ready for review; it is not merged.
- PR #483 dependency-input consolidation has passed exact-head dependency-lock compilation, tests and container build and is ready for review; the generated hash-lock proposal remains a separate follow-up.
- PR #484 setup-definition linking adds an admin-queue workflow, active-admin verification, append-only audit metadata and a conditional request-state transition. Exact-head Tests run `51858525103` passed with 1,754 tests and 7 warnings; Container build/startup run `51858525078` passed. The API test covers CSRF/admin enforcement, exact checksum matching and customer-view privacy.
- PR #472 adds the separate Host Worker. Exact-head Tests run `51858609515` passed with 1,826 tests and 7 warnings; Container build/startup and Ubuntu 24.04 install/recovery/rollback run `51858609577` passed; independent package run `51858609563` passed. Pull-request package builds have read-only repository permissions and the tag-only publisher alone receives release-write permission. A real VM reboot/boot-triggered heartbeat test, remote pairing and authenticated heartbeat ingestion remain outstanding.
- The last published beta remains `0.1.0-beta.48`, built from `c29a9c9d720325506566e71db2af0726d9e58172`. This is historical and is not a verified image for current main.
- No current-main GHCR tag/digest or new beta publication has been verified. Do not treat the moving `latest-beta` tag as proof that an image contains current main.
- The manual [image publishing workflow](https://github.com/lcswolf/orinoco-ai/actions/workflows/publish-container.yml) publishes beta images from reviewed main. Before installation, record and verify the immutable `sha-<commit>` tag and registry digest. A PR container build or a green main container build does not publish an image.
- Orinoco remains an active community/staging beta, not production-ready. Automated checks, disposable staging acceptance and live customer-facing acceptance are separate gates.

See [Project Status](docs/PROJECT_STATUS.md) for implementation boundaries and the next acceptance priorities.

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
