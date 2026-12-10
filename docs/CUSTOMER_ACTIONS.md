# Customer-requested Discord actions and audit history

## Customer experience

Discord is the customer interface. Customers use Discord without an Orinoco web account. General questions in DMs do not require linking; customer-specific Pterodactyl information requires a verified Panel account linked through the private Discord /link modal. Guild replies must never disclose private server data; customer-specific results are delivered privately.

## Capability boundary

The capability registry in `orinoco/actions/capabilities.py` is application-owned. The language model receives a concise representation of the registry, and administrators can inspect the same registry in the dashboard. The model cannot create capabilities, grant permissions, select arbitrary server IDs or enable an unavailable integration.

Current capabilities include general Discord support, customer-scoped server inventory and resource reads, explicit public Minecraft status checks, and a gated start/stop/restart workflow. Customer power actions are disabled by default and require the administrator setting **Hosting support → Customer server power actions** as well as the Hosting Support module and configured Panel URL. Server configuration changes, file management, plugin installation and destructive kill operations remain unavailable.

A capability's implementation status is not permission to use it for every user. Each customer-specific operation must also be checked against the linked Discord identity, current customer account, freshly retrieved server inventory, integration status and the operation's own scope.

## Action lifecycle requirements

Every customer-requested power operation must pass all of the following checks:

1. Resolve the Discord identity and require an active verified Discord-to-Panel account link for private server operations.
2. Retrieve the customer's current Pterodactyl server inventory and select the target only from that response.
3. Resolve a canonical operation from an application allowlist. Never execute free-form model-generated commands or URLs.
4. Check the capability registry, integration configuration, customer ownership, provider permissions and server state.
5. Record the request in the audit database before asking for confirmation or attempting execution.
6. Obtain an explicit confirmation for disruptive or irreversible operations. A confirmation must be bound to the exact action reference, user, server and operation, and must expire.
7. Revalidate ownership and permission immediately before execution.
8. Execute only through a narrowly scoped Pterodactyl adapter.
9. Verify the outcome using a separate read-only status check.
10. Record the final result, verification outcome and a sanitised reason for any failure.

Unsupported actions must be recorded as unavailable and explained honestly. A successful HTTP request is not sufficient evidence that the requested server change took effect.

## Administrator audit trail

The Orinoco Admin Dashboard exposes the cross-customer action history and the application capability registry. Administrators can filter by customer account, server, canonical operation, lifecycle status, source and date range. Customers request and confirm operations in Discord DMs. The administrator audit trail remains in the Orinoco Admin Dashboard; a Discord-native customer history command is not yet available. Audit events include a stable action reference, account owner, Discord source identity, target server identifier, canonical operation, source, lifecycle status, confirmation state, safe result summary, error code and verification status.

The SQLite schema v23 `action_audit_events` table is the source of truth. Each lifecycle update is a new event; existing events are not edited. The audit event links to the exact expiring approval ID, allowing expired, revoked and policy-invalidated requests to be reconciled in the audit trail. A redacted JSON Lines mirror is written to the private application data directory as `logs/orinoco-actions.jsonl`, with bounded rotation and owner-only permissions. Administrators can view the latest records in the dashboard and download the rotated log.

Do not store Discord message bodies, model prompts or replies, credentials, API tokens, linking codes, raw provider responses or tracebacks in action records. The log mirror is operational evidence, not a replacement for the database audit stream. If mirror writing fails, the database record remains authoritative and the failure is reported to the application log.

## Current implementation status

The audit schema, append-only event writer, bounded JSONL mirror, administrator history endpoint, log download and runtime-aware capability registry are implemented. Discord-native Panel account linking is implemented: customers use the DM-only `/link` modal to submit their own Panel username and Client API key, with the operator Application API key used only for the fixed identity cross-check. The Pterodactyl adapter exposes only start, stop and restart signals. Requests are bound to the linked customer, exact inventory server, provider permission and expiring single-use approval. Confirmation is via DM-only `/approve_action` or `/reject_action` slash commands. The setting is disabled by default. Live disposable-Panel and Discord acceptance remains mandatory before enabling it for customers.

All live Discord and Pterodactyl acceptance must use disposable test accounts and servers. Do not test write operations against customer infrastructure.
