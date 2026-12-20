# Orinoco-managed Panel and Wings migration

**Status: proposed design for PR #430; not implemented or safe for production yet.**

## Goal

Expose a private, administrator-only Update Manager in Orinoco. It can detect a supported Panel 1.x installation, identify the available Panel 2.x release, check every registered Wings node, guide the operator through the major migration, and report the result. The first supported migration is Panel 1.x to 2.0. This is not a generic unattended updater.

## Deployment boundary

Orinoco runs inside its own managed container. The Panel and Wings run on infrastructure hosts, and Wings may be installed on several separate node machines. The Orinoco application container must not receive host root access, Docker socket access, SSH private keys, or unrestricted command execution.

Use a separate, small maintenance agent installed by the infrastructure operator on the Panel host and, where required, on each Wings node. The agent:
- exposes only a fixed, versioned set of maintenance operations;
- runs as an unprivileged service and delegates narrowly allowlisted privileged steps to a root-owned helper;
- authenticates to Orinoco using mutually authenticated TLS or short-lived, individually revocable credentials;
- accepts signed, expiring, uniquely identified jobs, rejects replayed jobs, and reports bounded structured progress;
- never accepts arbitrary shell commands, paths, URLs, scripts, or user-supplied arguments;
- has no access to customer server files or customer Client API credentials.

Prefer an outbound agent connection/polling model so infrastructure management ports do not need to be exposed publicly. If the agent cannot authenticate or Orinoco is unavailable, no maintenance action is performed.

## Update Manager UI

Visible only to the installation owner and explicitly authorised Orinoco web administrators. Discord roles and customer accounts do not grant access.

The page should show:
- detected Panel version, supported target version and release notes link;
- PHP/runtime/database/extension/disk-space prerequisites;
- backup status and timestamp, including whether a restore point was verified;
- every registered Wings node, its current version, connectivity and compatibility result;
- migration stage, progress, last successful checkpoint and actionable failure details;
- post-migration health: Panel web check, queue worker, scheduler, node connectivity and Wings service health.

The UI must distinguish **Check for updates** (read-only) from **Prepare migration** and **Start migration** (state-changing). The final action requires a fresh administrator confirmation after preflight and backup verification. Show a clear maintenance warning and expected service interruption before confirmation.

Do not automatically migrate on a timer. It is acceptable to check release availability periodically and notify the administrator, but the migration itself is manually approved.

## Migration workflow

1. **Discover:** query the official release source and identify a stable 2.0 target. Pin the exact release tag and immutable asset/checksum metadata used for the job.
2. **Preflight:** verify the installed Panel is on a supported 1.x release and first update it to the latest required 1.x release using the official 1.x procedure. Verify OS, PHP 8.3+, required extensions, database version, disk space, file ownership, web server configuration, Redis and queue services.
3. **Compatibility:** check installed billing modules, custom themes and extensions against Panel 2.0 changes. Flag unsupported or unknown integrations as blockers for operator review; do not assume compatibility.
4. **Nodes:** contact each registered Wings agent and check its version, architecture, configuration and connectivity. Do not update Wings blindly. Require the documented supported version for the selected Panel target and provide a per-node action/confirmation where a Wings update is necessary.
5. **Back up:** create and verify database, .env (including APP_KEY), application files and relevant web server configuration backups. Store them outside the Panel directory with restrictive permissions. A backup is not considered ready merely because a command exited zero; verification must succeed.
6. **Isolated rehearsal:** require a successful rehearsal on an isolated copy before production migration. The copy must not be able to contact live Wings nodes, mail, backup storage or webhooks; use separate Redis and keep its queue worker and cron stopped.
7. **Migrate:** follow the official side-by-side 1.x-to-2.0 procedure. Install 2.0 in a separate directory, migrate the database, apply the documented web server changes, and switch directories only at the documented point. Retain the old 1.x directory and backups.
8. **Verify:** check Panel web/login, queue worker, cron, all Wings node connections, server console, file manager, SFTP, backups and connected billing/provisioning workflows. Record each check independently.
9. **Complete or recover:** mark success only when all required checks pass. On failure, stop and present the exact failed stage. Never automatically restore an old application directory against a migrated database. Rollback must follow the official database-aware procedure and require explicit administrator approval.

## Safety and audit

- Every job has a unique ID, requesting administrator, target hosts, pinned versions, timestamps, stage transitions and final result.
- Record actions and outcomes in the Orinoco administrator audit log. Never log credentials, private keys, .env contents, database dumps or customer data.
- Use a distributed lock so only one Panel migration can run at a time; node operations are individually locked.
- Enforce job timeouts, bounded output, cancellation only at safe checkpoints and explicit handling of interrupted jobs.
- A lost connection must not cause the agent to guess whether a migration succeeded. On reconnect it reports the durable job state.
- The agent rejects all operations outside the allowlist and validates all release identifiers and local installation paths.
- The application must never use customer-scoped Client API credentials for infrastructure administration.

## Delivery stages

1. Read-only release checks and agent health/status.
2. Preflight report and verified backup workflow.
3. Panel 1.x-to-2.0 migration on a disposable environment.
4. Per-node Wings compatibility and explicitly approved update workflow, only where required.
5. Full Orinoco UI integration, audit trail, failure recovery and live acceptance.

## Official references

- [Upgrade from Panel 1.x to 2.0](https://docs.pterodactyl.io/v2/upgrading/upgrading-from-v1)
- [Test the upgrade on a copy](https://docs.pterodactyl.io/v2/upgrading/testing-the-upgrade)
- [Panel 2.x requirements and updating](https://docs.pterodactyl.io/v2/panel/updating)
- [Wings upgrading](https://docs.pterodactyl.io/v2/wings/upgrading)

The exact supported Wings versions and all migration commands must be confirmed against the official documentation for the pinned Panel 2.0 release before implementation. This design does not claim that an agent, UI, or migration is already implemented.
