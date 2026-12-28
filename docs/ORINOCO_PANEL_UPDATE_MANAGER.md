# Orinoco-managed Panel and Wings migration

**Status: design plus an initial protocol-validation foundation in PR #430; not implemented or safe for production yet.**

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

## Infrastructure worker and Wings self-healing

The Update Manager is also the foundation for a broader Orinoco Infrastructure Manager. Install a small, separately managed worker on the Panel host and on each Wings node. Orinoco remains the coordinator; the worker performs only fixed operations on its own host.

The first recovery policy is deliberately conservative:
- Perform an application-level Wings health check and a separate service/process check. A live systemd process alone does not prove the node is accepting work.
- Require three consecutive confirmed failures before recommending an automatic restart. An unknown result, timeout caused by Orinoco, or missing heartbeat alone must not be treated as proof that Wings is down.
- Permit at most two automatic restart attempts per node in a rolling hour, with a 15-minute cooldown between attempts. Open a circuit breaker and alert an administrator when the limit is reached.
- After a restart, require successful health observations before declaring recovery. Keep the incident, restart reason, agent result and recovery outcome in the audit history.
- Do not restart a healthy service, repeatedly restart a flapping node, or restart Panel services as part of the Wings watchdog.
- The initial remote maintenance allowlist contains no service-restart operation, including `wings.restart`. Any future restart workflow requires a separate security review, explicit operator approval, maintenance-window handling and disposable-host acceptance; it must never be exposed as a generic command.

The initial Orinoco-side watchdog policy is implemented in `orinoco/panel_updates/watchdog.py`, with tests for failure thresholds, unknown observations, cooldowns, hourly restart limits, circuit-breaker recovery and invalid policy limits. It returns a recovery decision only; no systemd action or live node connection is implemented yet.

#### Node resource monitoring

Each approved node agent should periodically report a bounded resource snapshot to Orinoco. The initial metric set is:
- CPU utilisation and one-minute load average normalised by logical CPU count;
- physical memory and swap utilisation;
- filesystem capacity and inode utilisation (reported per monitored mount in the eventual agent protocol);
- cumulative network receive/transmit bytes and interface error counters;
- sample timestamp, agent version and collection status.

Resource readings are distinct from Wings application health. A node can have healthy Wings while memory, disk or inode capacity is under pressure. Orinoco should retain time-series history so administrators can see trends, identify recurring saturation and distinguish a brief spike from sustained pressure. The UI should show current values, recent trend, last sample time and stale/unknown status.

The initial policy evaluator is implemented in `orinoco/panel_updates/resources.py`. Default warning/critical thresholds are CPU 85/95%, memory 85/95%, swap 50/80%, disk 80/90%, inode 80/90%, and normalised load 1.5/3.0. These are starting defaults, not universal capacity targets; administrators must be able to tune them per node. Missing or invalid telemetry must be shown as unknown, never silently treated as zero. Network counters are collected as counters and converted to rates only when consecutive valid samples are available.

Resource alerts should support sustained-condition windows, deduplication, recovery notifications and per-node thresholds before production rollout. High resource use is initially alert-only: it must not automatically reboot a host, kill customer processes, resize resources or restart Wings. Any future remediation must be a separate, explicitly allowlisted and audited operation with its own safety policy. Telemetry must be bounded, authenticated, rate-limited and must not include customer process command lines, environment variables, file contents or other customer data.

The resource evaluator validates and classifies supplied samples only. The host agent, authenticated telemetry transport, persistent history, alerting and UI are not implemented yet.

## Node onboarding and lifecycle

Node registration must use an administrator-created, short-lived, single-use enrollment token bound to the intended node identity. The worker establishes an authenticated outbound connection, proves possession of its node credential, and reports a minimal inventory (agent version, Wings version, OS/architecture, service state and health). Administrators review and approve the node before it becomes managed. Credentials are individually revocable and rotatable; never reuse customer Client API keys or expose an unauthenticated registration endpoint.

### Add Node wizard and generated installer

The administrator UI should provide an **Add Node** wizard that makes secure worker installation straightforward without turning enrollment into remote root access.

1. Select the node role (Wings node or Panel host), then choose a supported operating system/package target. A node worker must not receive Panel-host capabilities; a Panel worker must not receive node-only privileges unless explicitly required.
2. Orinoco creates a pending node record and a short-lived, single-use enrollment credential bound to that record, selected role and intended node identity. The UI shows the expiry and allows revocation. Regenerating a credential invalidates the previous one.
3. The UI generates a copyable, role-specific bootstrap command using a pinned installer release. The command must not contain a long-lived API key, admin password or reusable secret. The installer prompts for the one-time credential through a non-echoing terminal input (or another protected input channel), rather than putting it in shell history or process arguments.
4. The bootstrap process checks OS/architecture compatibility, downloads the exact installer/package over TLS, verifies its signature and pinned checksum, displays what it will install, and requires local administrator confirmation before making changes. Do not use an unauthenticated `curl | bash` pattern or execute mutable `latest` scripts.
5. The installer creates a dedicated unprivileged service account, installs the worker and narrowly scoped privileged helper, configures outbound-only authenticated communication, enables the service, and submits enrollment. It must not open an inbound management port.
6. The new worker reports its identity, OS/architecture, agent version, Wings version (where applicable), service health and resource inventory. Orinoco shows it as **Pending approval** until an authorised administrator reviews and approves it.
7. The wizard reports each stage and gives actionable, redacted errors. It must support safe retry and cleanup of a failed partial install without silently enrolling a different host.

The installer is a bootstrap mechanism only. It must not install Wings itself, create customer servers, alter allocations, import customer data, or run game server installation scripts. Installing or provisioning Wings is a separate, explicitly selected infrastructure workflow with its own preflight, confirmation and recovery plan. If the selected node is not already running Wings, show that state clearly rather than implying it is ready to host customer servers.

The UI should offer a fresh command/credential on demand, show copy buttons for the command and one-time token separately, and clearly warn that the token must be treated as a secret. Tokens should expire quickly (for example, within ten minutes), be single-use, be stored hashed where practical, and be invalidated after successful enrollment, expiry or administrator revocation. Record who created/approved enrollment and when. Never place the credential in URLs, logs, analytics, support bundles or command output.

New nodes start in a pending state. Orinoco must not provision customer servers, change allocations, import definitions or execute install scripts merely because a node was registered. Node removal first disables new maintenance jobs, then revokes credentials and records the final inventory.

## Update Manager UI

Visible only to the installation owner and explicitly authorised Orinoco web administrators. Discord roles and customer accounts do not grant access.

The page should show:
- detected Panel version, supported target version and release notes link;
- PHP/runtime/database/extension/disk-space prerequisites;
- backup status and timestamp, including whether a restore point was verified;
- every registered Wings node, its current version, connectivity and compatibility result;
- migration stage, progress, last successful checkpoint and actionable failure details;
- post-migration health: Panel web check, queue worker, scheduler, node connectivity and Wings service health.

The UI must distinguish **Check for updates** (read-only) from **Prepare migration** and **Start migration** (state-changing). The final action requires a fresh administrator confirmation after preflight and backup verification. Show a clear maintenance warning and expected service interruption before confirmation. A verified pre-change backup is a hard prerequisite for every migration or infrastructure update; there must be no bypass or force option. Include a dedicated Restore Centre so administrators can inspect, verify and restore retained recovery points.

Do not automatically migrate on a timer. It is acceptable to check release availability periodically and notify the administrator, but the migration itself is manually approved.

## Migration workflow

1. **Discover:** query the official release source and identify a stable 2.0 target. Pin the exact release tag and immutable asset/checksum metadata used for the job.
2. **Preflight:** verify the installed Panel is on a supported 1.x release and first update it to the latest required 1.x release using the official 1.x procedure. Verify OS, PHP 8.3+, required extensions, database version, disk space, file ownership, web server configuration, Redis and queue services.
3. **Compatibility:** check installed billing modules, custom themes and extensions against Panel 2.0 changes. Flag unsupported or unknown integrations as blockers for operator review; do not assume compatibility.
4. **Nodes:** contact each registered Wings agent and check its version, architecture, configuration and connectivity. Do not update Wings blindly. Require the documented supported version for the selected Panel target and provide a per-node action/confirmation where a Wings update is necessary.
5. **Back up (mandatory):** automatically create a complete pre-change recovery point before every migration or update. Include the Panel database, .env (including APP_KEY), application files, relevant web-server configuration and the configuration/state required to recover affected Wings nodes. Record exact component versions, timestamps, file inventory, sizes and cryptographic hashes in a manifest. Store backups outside the Panel installation with restrictive permissions and, where configured, copy them to independent off-host storage. A backup is not considered ready merely because a command exited zero: verify archive readability, hashes, database integrity and required files. Block the operation if any required backup or verification step fails.
6. **Isolated rehearsal:** require a successful rehearsal on an isolated copy before production migration. The copy must not be able to contact live Wings nodes, mail, backup storage or webhooks; use separate Redis and keep its queue worker and cron stopped.
7. **Migrate:** follow the official side-by-side 1.x-to-2.0 procedure. Install 2.0 in a separate directory, migrate the database, apply the documented web server changes, and switch directories only at the documented point. Retain the old 1.x directory and backups.
8. **Verify:** check Panel web/login, queue worker, cron, all Wings node connections, server console, file manager, SFTP, backups and connected billing/provisioning workflows. Record each check independently.
9. **Complete or recover:** mark success only when all required checks pass. On failure, stop and present the exact failed stage. Never automatically restore an old application directory against a migrated database. Rollback must follow the official database-aware procedure and require explicit administrator approval.

## Restore Centre

Restore is a first-class administrator feature, not an emergency shell-only procedure. The Restore Centre must:
- list recovery points with creation time, source host, Panel/Wings versions, backup scope, size, off-host copy status and verification result;
- allow an administrator to run a fresh integrity verification before restore, and clearly mark missing, corrupt, incomplete or incompatible backups as unavailable;
- show exactly which components will be restored and which data will be overwritten before the final confirmation;
- restore the database and matching application/configuration versions as one coordinated recovery operation, never old Panel files against a newer migrated database;
- restore Wings configuration/binary only for explicitly selected registered nodes and only from a compatible recovery point;
- preserve a separate snapshot of the current failed state before attempting recovery, where technically possible;
- stop relevant services in a controlled order, restore files and database, apply the matching documented schema state, then restart and verify services;
- verify Panel login, database integrity, queue worker, scheduler, node connectivity and Wings health after restore;
- record the initiating administrator, selected recovery point, components restored, timestamps, result and any manual follow-up in the audit log.

A restore must require explicit administrator confirmation and a clear warning that changes made after the selected recovery point may be lost. Never prune the last known-good verified recovery point, and never delete the pre-migration backup as part of a successful migration.

## Safety and audit

- Every job has a unique ID, requesting administrator, target hosts, pinned versions, timestamps, stage transitions and final result.
- A migration/update cannot proceed without a verified backup manifest and a restorable recovery point. Backup verification failure is a hard stop.
- Retention policy must preserve the last known-good verified backup and the pre-migration recovery point until a later successful backup and an explicit retention check.
- Record actions and outcomes in the Orinoco administrator audit log. Never log credentials, private keys, .env contents, database dumps or customer data.
- Use a distributed lock so only one Panel migration can run at a time; node operations are individually locked.
- Enforce job timeouts, bounded output, cancellation only at safe checkpoints and explicit handling of interrupted jobs.
- A lost connection must not cause the agent to guess whether a migration succeeded. On reconnect it reports the durable job state.
- The agent rejects all operations outside the allowlist and validates all release identifiers and local installation paths.
- The application must never use customer-scoped Client API credentials for infrastructure administration.

## Implementation progress

The first code foundation now defines a version-one maintenance job envelope with HMAC-SHA256 authentication, a five-minute maximum lifetime, agent/target identity checks, a fixed operation allowlist, an empty-argument contract (so commands and filesystem paths cannot be smuggled in), and a durable SQLite replay ledger with unique job and nonce constraints. Unit tests cover valid jobs, replay across process restarts, wrong-agent delivery, expiry, tampering, short keys and rejected operations. This is validation code only: it does not yet dispatch jobs, run a host agent, persist agent registrations, expose API routes or execute any Panel/Wings operation. The allowlisted operation names are protocol identifiers, not implemented capabilities.

## Delivery stages

1. Read-only release checks, agent health/status and node enrollment.
2. Bounded Wings health monitoring, controlled restart requests, circuit breaker and incident history.\n3. Mandatory backup creation, manifest, integrity verification and protected retention.
3. Restore Centre and database-aware restore rehearsals on a disposable environment.
4. Panel 1.x-to-2.0 migration on a disposable environment.
5. Per-node Wings compatibility and explicitly approved update workflow, only where required.
6. Full Orinoco UI integration, audit trail, failure recovery and live acceptance.

## Official references

- [Upgrade from Panel 1.x to 2.0](https://docs.pterodactyl.io/v2/upgrading/upgrading-from-v1)
- [Test the upgrade on a copy](https://docs.pterodactyl.io/v2/upgrading/testing-the-upgrade)
- [Panel 2.x requirements and updating](https://docs.pterodactyl.io/v2/panel/updating)
- [Wings upgrading](https://docs.pterodactyl.io/v2/wings/upgrading)

The exact supported Wings versions and all migration commands must be confirmed against the official documentation for the pinned Panel 2.0 release before implementation. This design does not claim that an agent, UI, or migration is already implemented.
