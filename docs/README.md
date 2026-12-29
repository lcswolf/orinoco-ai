# Orinoco documentation

This page is the documentation starting point. If you are new to Orinoco, begin with the User and Setup Guide; if you are changing the project, read the Development and Contributing guides first.

## Choose your path

| I want to… | Read |
| --- | --- |
| Understand what works today and what is still planned | [Project Status](PROJECT_STATUS.md) |
| See the latest merged-source audit and outstanding release gates | [Post-merge audit](POST_MERGE_AUDIT.md) |
| Review the 10 December repository, branch, PR and release audit | [Repository audit](REPOSITORY_AUDIT_2026-12-10.md) |
| Review branch/PR inventory and safe repository cleanup | [Repository Housekeeping](REPOSITORY_HOUSEKEEPING.md) |
| See the historical 2 December merged-branch cleanup snapshot (not a current deletion list) | [Branch Cleanup Candidates (2 Dec 2026)](BRANCH_CLEANUP_CANDIDATES_2026-12-02.md) |
| Install or use Orinoco (preview/staging only) | [User and Setup Guide](USER_GUIDE.md) |
| Install with standalone Docker Compose | [Docker Compose installation](DOCKER_COMPOSE.md) |
| Import and configure the Pterodactyl Egg | [Pterodactyl Egg](PTERODACTYL_EGG.md) |
| Understand Discord support and channel behaviour | [Discord Integration](DISCORD_INTEGRATION.md) |
| Review the Discord community-staff access model and current implementation status | [Discord Community Staff Access](DISCORD_COMMUNITY_ACCESS.md) |
| Manage Discord community staff grants and review remaining security gates | [Discord Staff Access](DISCORD_STAFF_ACCESS_IMPLEMENTATION.md) |
| Link a customer's Cymru Hosting Game Panel account privately in Discord | [Discord Pterodactyl Linking](DISCORD_PTERODACTYL_LINKING.md) |
| Run the current disposable Discord/Pterodactyl staging test | [Discord Staging Runbook](DISCORD_STAGING.md) |
| Read the superseded shared-VPS test proposal | [Legacy Test VPS Runbook](TEST_VPS_RUNBOOK.md) |
| Run an alternative standalone Docker test on Linode | [Linode Disposable Test](LINODE_DISPOSABLE_TEST.md) |
| Understand the application and deployment design | [Architecture](ARCHITECTURE.md) |
| Understand Panel-first management and its limits | [Panel Management](PANEL_MANAGEMENT.md) |
| Understand the planned Orinoco-owned settings and configuration control plane | [Administrator Settings Architecture](ADMIN_SETTINGS_ARCHITECTURE.md) |
| Configure public/private network access | [Network Deployment](NETWORK_DEPLOYMENT.md) |
| Understand automatic research, shared evidence caching and the planned knowledge refresh system | [Research Subsystem](RESEARCH_SUBSYSTEM.md) |
| Configure freshness and source verification for shared support answers | [Support Knowledge Freshness](SUPPORT_KNOWLEDGE_FRESHNESS.md) |
| Evaluate Welsh and English model quality | [Language Support](LANGUAGE_SUPPORT.md) |
| Configure and test the optional Discord text worker | [Discord Integration](DISCORD_INTEGRATION.md) and [Discord Staging Runbook](DISCORD_STAGING.md) |
| Review the planned admin Host Worker test centre and its security/acceptance contract | [Host Worker Test Centre](HOST_WORKER_TEST_CENTRE.md) |
| Review Host Worker pairing, mTLS heartbeat and disposable-VM acceptance boundaries | [Host Worker Pairing Implementation](HOST_WORKER_PAIRING_IMPLEMENTATION.md) |
| Review Host Worker CA key custody, rotation, revocation and recovery gates | [Host Worker CA key custody](HOST_WORKER_CA_KEY_CUSTODY.md) |
| Develop and test locally | [Development](DEVELOPMENT.md) |
| Update an image or recover/roll back | [Updating and Rollback](UPDATING.md) |
| Review detailed security and deployment release gates | [Pre-release Audit](PRE_RELEASE_AUDIT.md) |

For security reporting and handling sensitive information, see the repository's [Security Policy](../SECURITY.md). For contribution workflow and required documentation updates, see [CONTRIBUTING.md](../CONTRIBUTING.md).

## Deployment options

Orinoco uses the same Docker image in both supported deployment approaches:

- **Standalone Docker Compose:** Docker Engine and Compose manage the container directly. The operator is responsible for host networking, persistent storage, secrets, monitoring and backups.
- **Pterodactyl Panel:** Pterodactyl manages the Docker container through an Egg, server allocation, resource limits, console and Panel backup features. Wings and the Panel are not required for standalone Compose.

These are two ways to manage the same application, not separate editions. Keep the detailed steps in the deployment-specific guides and update both whenever shared image requirements change.

## Documentation conventions

Documentation must describe the repository as it exists, not as the roadmap hopes it will become.

- **Implemented** means code exists; it does not automatically mean production-ready.
- **Automated-test verified** means the named automated tests passed on the stated commit.
- **Staging tested** means the feature was exercised in a disposable environment representative of the deployment target.
- **Production verified** means the exact production configuration was tested and accepted.
- **Planned / design requirement** means the behaviour is agreed or documented but is not implemented.

When describing a release or test, record the exact image tag/digest, commit, environment and result where available. Never treat a green CI build as proof of a successful public image pull or live deployment.

Keep one canonical source for detailed instructions and link to it from other pages. When a setting changes, update its code/Egg definition, Compose template, user-facing guide, operator instructions and status notes together. Keep commands, variable names, defaults, paths, ports and supported versions synchronized.

Use British English spelling in user-facing documentation. Prefer short task-oriented headings, explain prerequisites before commands, and include a recovery or rollback note for operations that can affect persistent data. Clearly distinguish host/infrastructure administration from normal Panel-based Orinoco operation.

Do not include credentials, tokens, private data, real user logs or unredacted support bundles in examples. Use obvious placeholders such as YOUR_DOMAIN and explain which values an operator must replace.
