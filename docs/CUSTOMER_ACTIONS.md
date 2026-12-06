# Customer-requested Discord actions and audit history

## Customer experience

Discord is the customer interface. Customers can ask general questions in DMs without linking an Orinoco account. Account linking is required before Orinoco can retrieve customer-specific Pterodactyl server information. Guild replies must never disclose private server data; customer-specific results are delivered privately.

## Capability boundary

The capability registry in `orinoco/actions/capabilities.py` is application-owned. The language model receives a concise representation of the registry, and administrators can inspect the same registry in the dashboard. The model cannot create capabilities, grant permissions, select arbitrary server IDs or enable an unavailable integration.

Current capabilities include general Discord support, customer-scoped server inventory and resource reads, and explicit public Minecraft status checks. A narrow start/stop/restart adapter and owner-confirmation workflow are implemented, but are disabled by default and require an explicit administrator opt-in. Server configuration changes, file management and plugin installation remain unavailable.

A capability's implementation status is not permission to use it for every user. Each customer-specific operation must also be checked against the linked Discord identity, current customer account, freshly retrieved server inventory, integration status and the operation's own scope.

## Action lifecycle requirements

Every customer-requested power mutation must satisfy all of the following:

1. Resolve the Discord identity and require an active linked Orinoco account for private server operations.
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

The Orinoco Admin Dashboard exposes the cross-customer action history and application capability registry. Signed-in customers can view only their own action history under **My server activity**; they submit and confirm requests through private Discord DMs. Audit events include a stable action reference, account owner, Discord source identity, target server identifier, canonical operation, source, lifecycle status, confirmation state, safe result summary, error code and verification status.

The SQLite `action_audit_events` table is the source of truth. Each lifecycle update is a new event; existing events are not edited. A redacted JSON Lines mirror is written to the private application data directory as `logs/orinoco-actions.jsonl`, with bounded rotation and owner-only permissions. Administrators can view the latest records in the dashboard and download the rotated log.

Do not store Discord message bodies, model prompts or replies, credentials, API tokens, linking codes, raw provider responses or tracebacks in action records. The log mirror is operational evidence, not a replacement for the database audit stream. If mirror writing fails, the database record remains authoritative and the failure is reported to the application log.

## Current implementation status

The append-only audit schema, bounded JSONL mirror, admin history/log download, customer-scoped history API/UI, runtime-aware capability registry, and a narrow Pterodactyl start/stop/restart workflow are implemented in this development branch. General Discord DMs are controlled by `discord.dm_support_enabled`, which is off by default until the Discord Developer Portal Message Content Intent is enabled. Customer power actions require `hosting.customer_power_actions`, which defaults to false and requires a restart after changing. When enabled, actions are available only in DMs, only for servers returned by that customer's linked Client API key, only when the key grants the exact `control.start`, `control.stop` or `control.restart` permission, and only after a five-minute, exact-intent, single-use customer confirmation. The workflow rechecks ownership and permissions before execution and records a separate post-action status check. This remains untested against a live disposable Panel; do not enable it on production until staging acceptance passes. Configuration edits, file operations, plugin installation and panel administration remain unavailable.

All live Discord and Pterodactyl acceptance must use disposable test accounts and servers. Do not test write operations against customer infrastructure.
