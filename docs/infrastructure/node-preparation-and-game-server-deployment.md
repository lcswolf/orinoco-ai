# Node preparation and game-server deployment architecture

## Purpose

Orinoco should be able to prepare an adopted physical/virtual host for the Cymru Hosting Game Panel and, when explicitly requested, deploy a game-server instance onto that host. These are separate workflows with different permissions, audit events and rollback boundaries.

This document defines the safe target architecture. It does not claim the deployment workflow is implemented.

## Two distinct workflows

### A. Prepare a host node

1. Staff discovers a supplier server through a read-only supplier adapter or imports it manually.
2. Staff explicitly selects **Adopt Server** and confirms the target Game Panel/provider.
3. Orinoco verifies host identity, supported OS/version, connectivity, capacity, storage, network and compatibility.
4. Orinoco generates a short-lived, single-use bootstrap credential and a reviewable Ubuntu installation command.
5. An operator runs the command on the selected host (or later approves a verified cloud-init path).
6. A restricted host worker enrols, proves possession of its per-node identity and reports bounded health/capacity data.
7. A separate, least-privileged Game Panel adapter performs supported node registration/configuration through documented APIs.
8. Orinoco verifies the resulting node state and records an audit trail.

Host preparation may install the supported container runtime and required host services, configure only explicitly approved firewall rules, install the Orinoco host worker, and prepare the node for the selected Game Panel. It must not deploy customer game servers automatically.

### B. Deploy a game server

1. An authorised staff member or permitted customer workflow selects a game, supported version, target node/region and allocation.
2. Orinoco checks the target node's live capacity, available ports/allocations, storage, game compatibility, image/runtime requirements and policy limits.
3. Orinoco presents a deployment preview: node, game/version, resources, ports, storage, network exposure, expected cost/capacity impact and actions.
4. The user explicitly confirms. Customer deployments must be restricted to the customer's own account and permitted resource quota.
5. Orinoco creates the server through the documented Game Panel API using a narrowly scoped operator integration, or invokes a reviewed provider-specific deployment workflow. It never writes directly to the Panel database.
6. Orinoco tracks durable job states, installs/configures the selected game server using approved Panel templates/images, waits for readiness and performs a health check.
7. The user receives the server ID, connection details, status and any required next steps.

## Security boundaries

- Supplier adapters remain inventory-only by default. Buying, cancellation, power, reinstall and resize are separate future permissions and workflows.
- No arbitrary remote shell, SSH key distribution, Docker socket exposure, or unrestricted command execution from the Orinoco application container.
- Host bootstrap credentials are high-entropy, short-lived, single-use, bound to supplier/account/service identity, target node and install plan. Store only a verifier/hash where feasible; enforce expiry, revocation and replay protection.
- After bootstrap, issue a unique per-node identity with rotation and revocation. Do not reuse bootstrap tokens as long-term credentials.
- Keep supplier credentials, Panel operator credentials and node identities in the approved secret store, never ordinary configuration, logs, command history or customer-visible output.
- The host worker runs as a dedicated unprivileged service account; privileged installation is a bounded, reviewed bootstrap phase only.
- All jobs have durable states, idempotency keys, timeouts, bounded retries, cancellation rules, audit records and redacted logs.
- Customer deployments are tenant-scoped. Staff-only host adoption and infrastructure management never become available merely because a user has a Discord staff role.
- No automatic purchase, cancellation, reboot, reinstall, resize, node retirement or destructive cleanup.
- Never expose internal supplier names or technical panel terminology in customer-facing wording; use **Cymru Hosting Game Panel** / **Game Panel**.

## Supported platform and rollout

- Ubuntu LTS is the primary host OS, starting with the currently tested Ubuntu 24.04 path.
- Do not advertise other distributions until installer and worker tests pass on them.
- First milestone: safe host adoption, bootstrap and heartbeat.
- Second milestone: documented Game Panel node registration and verification.
- Third milestone: one controlled game-server deployment path using an approved template/image and a disposable test node.
- Expand game types, versions and automation only after contract tests, disposable-host validation, permission checks and rollback tests.

## Required tests before production

- Bootstrap token expiry, single use, binding, replay, revocation and secret redaction.
- Installer idempotency, interrupted install recovery, rollback and unsupported OS rejection.
- Host identity mismatch and account/service mismatch rejection.
- Capacity, disk, port and allocation checks under concurrent jobs.
- Tenant isolation and role/permission checks.
- Game Panel API failure, timeout, partial create and safe retry behaviour.
- Game-server readiness/health check and failed deployment cleanup.
- No supplier write endpoint or arbitrary command path reachable from inventory/adoption APIs.
- End-to-end test on a disposable Ubuntu 24.04 host and a non-production Game Panel.

## Relationship to current work

- #439: guided node onboarding and Adopt a Server.
- #438: Ubuntu host worker and bounded heartbeat.
- #440: conservative resource recommendations.
- #430: Game Panel infrastructure adapter foundation.
- #432: customer-facing interaction and permissions.
- #433: bounded receive-only console diagnostics.

These are prerequisites/foundations, not evidence that automated game-server deployment is already available.
