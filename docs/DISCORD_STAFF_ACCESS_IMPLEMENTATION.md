# Discord community staff access

## Implementation status

The first administrative grant-management layer is implemented in the current feature branch:

- A fail-closed policy evaluator checks immutable Discord user ID, tenant, exact server resource, capability, expiry and revocation.
- SQLite schema v31 stores explicit grants, non-secret grant lifecycle events and bounded staff command access events.
- Orinoco Admin exposes CSRF-protected list, create, revoke and audit APIs.
- The Discord settings area includes a staff-grant form and a review/revoke list.
- A separate `/staff_servers` command provides read-only staff server discovery. It filters grants by immutable Discord user ID, excludes revoked/expired grants, resolves each tenant through the operator API, fetches current owner-scoped server inventory and applies the policy evaluator before showing exact server IDs. Discovery specifically requires an explicit `server.status` or `support.ask` capability; unrelated capabilities cannot reveal the server list. Guild responses are ephemeral; the command is hidden from public `/help`.
- Staff discovery decisions are appended to a dedicated, bounded SQLite audit journal with Discord actor ID, guild ID, command, capability, tenant, exact disclosed server ID, outcome and a fixed reason code. An admin-only API and Admin → Discord tools activity list expose the content-free event stream to Orinoco administrators only.

**Important: `/staff_servers` is discovery only, not server administration.** It performs no status, console, power, configuration or other server operation. No privileged mutation command is enabled. The policy evaluator is not yet wired into every future privileged slash command, modal, button, context menu or deferred interaction. Do not treat a saved grant as proof that the user can safely administer anything until that enforcement work and staging acceptance are complete.

## Grant model

Every grant is scoped to one explicit tenant/customer account and one immutable Discord user ID. Usernames, tags, nicknames, guild ownership and Discord roles are display/context only; they never authorise Orinoco access.

Role labels are Owner, Admin and Staff. They are descriptive labels; the actual authority comes from the explicit capability list and resource scope. A role label alone never grants an operation.

Scopes:

- **All servers:** explicit administrator grant for every server within the selected tenant only. It must not contain a resource allowlist.
- **Selected servers:** exact, non-empty server ID allowlist.
- **Delegated servers:** planned only. The Admin API, persistence layer and UI reject this scope until grantor-authority enforcement is connected and tested.

The policy denies missing, malformed, expired, revoked, actor-mismatched, tenant-mismatched, capability-mismatched and resource-mismatched grants. All-server scope never crosses the selected tenant boundary.

The pure delegation evaluator now requires an explicit `staff.delegate` capability, the same tenant, a non-expired/non-revoked grantor, a strict subset of the grantor's current resource and capability scope, and the Staff role label. Staff cannot delegate all-server scope or promote a recipient to Admin/Owner. This evaluator is covered by unit tests but is not yet wired into the Admin grant-creation route or a Discord staff command. To avoid creating records that imply delegation without enforcing its authority, delegated scope is currently rejected by both the API and persistence layer and is not offered in the Admin UI.

## Current Admin controls

The Discord settings area can create all-server or selected-server grants with a Discord ID, tenant/account ID, role label, capabilities, reason and optional expiry. Delegated grants are intentionally unavailable until grantor-authority enforcement is integrated. It can list active and revoked grants, show lifecycle audit, review recent staff command access events and revoke a grant. Only active Orinoco web administrators can create or revoke records; state-changing requests require CSRF validation.

The tenant ID is constrained to a numeric Game Panel account ID at the Admin request boundary, persistence layer and pure policy evaluator and is resolved through the configured operator-owned, read-only Game Panel Application API before a grant can be saved. Unknown IDs are rejected; an unavailable/rejected operator API is treated as a service/configuration failure rather than silently accepting the grant. For selected scope, Orinoco also fetches the account's current Application API server inventory and rejects any supplied server identifier not returned with that exact owner ID. The UI labels this as a verified Game Panel customer account ID. This confirms account existence and checks selected resources at grant time; it does not itself prove a particular Discord user owns that account or authorise a server operation. Before every live staff action, the executor must still re-resolve the current tenant/account and exact server inventory, then enforce the grant.

## Remaining work before live use

1. Determine and implement a safe live-status provider for staff. The operator Application API currently verifies tenant ownership and lists servers, but does not provide the Client API resource snapshot. Do not reuse customer Client API credentials or assume Application API inventory contains live CPU/memory/state.
2. Add staff-authorised read-only status and support actions only after that provider boundary is verified, with fresh policy checks at the command and every deferred/modal/component continuation; keep mutation commands disabled until shared approval and execution-time checks are wired.
3. Re-resolve the tenant/customer account and exact server inventory immediately before each provider operation.
4. Wire the existing pure grantor-authority evaluator into grant creation before re-enabling delegated scope; staff must never increase their own capabilities or resource scope.
5. Add safe owner bootstrap/recovery, grant editing and revocation propagation; the initial staff discovery actor/guild/resource audit is now persisted and admin-readable.
6. Test cross-customer isolation, Discord guild-owner mismatch, role/name spoofing, expiry, revocation, stale component interactions and concurrent grant changes.
7. Complete disposable staging with at least two guilds and multiple Discord identities before considering release.

No live customer Game Panel or Discord guild should be used for automated tests. Customer-server mutations remain separately governed by the shared approval engine and current execution-time permission checks.
