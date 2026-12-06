# Approval and Permissions Engine

**Status: policy contract, durable lifecycle primitives and admin endpoint-approval API implemented on the feature branch; browser UI and general provider execution integration remain future phases.**  
**Tracking:** [#63](https://github.com/lcswolf/orinoco-ai/issues/63)

## Purpose

Orinoco will eventually connect to customer systems and perform useful work. A shared approval and permissions engine must sit between the assistant's proposed plan and every provider operation. It is a security boundary, not a convenience feature or a prompt instruction.

The engine is provider-neutral. Pterodactyl, Docker, Linux hosts and future integrations must use the same authorization lifecycle while retaining provider-specific permission checks.

## Four independent gates

An operation may proceed only when every applicable gate succeeds:

1. **Identity:** the requester is authenticated and the session is current.
2. **Ownership and provider permission:** the resource belongs to the resolved tenant/account, and the provider confirms the credential can perform this exact operation on this exact resource.
3. **Policy and consent:** the administrator's policy allows the operation, and any required customer consent is active and covers this purpose.
4. **Approval:** a valid approval exists when the operation class requires one.

These gates are independent. Customer consent does not grant provider permissions. A provider API key does not grant Orinoco policy permission. An approval does not override either.

## Operation classes

| Class | Examples | Default |
| --- | --- | --- |
| Read-only | List own servers, inspect status and bounded diagnostics | Allow only after fresh identity, ownership, provider permission and policy checks |
| Reversible change | Start/stop/restart, edit an approved setting | Deny until explicitly enabled by policy; require operation-specific confirmation |
| High impact | Change allocations/resources, reinstall, delete, alter other customers | Administrator-controlled; excluded from initial customer automation |

A feature must declare its operation class and required provider capability. Unknown operations and unsupported capabilities are denied. No fallback to shell access, direct database access or unrestricted provider API calls is permitted.

## Approval lifecycle

An approval request must present a human-readable summary of:

- the authenticated requester and affected customer/tenant;
- the exact provider and resolved resource;
- the exact operation and proposed change;
- expected impact, risks and whether downtime/restart is involved;
- available backup/rollback protection and any limitations;
- the approval expiry.

The approval record must bind to an immutable canonical operation payload (or its cryptographic digest), tenant, resource, requester, operation class and relevant policy version. Editing any of these creates a new request.

Approvals are single-use, expiring and revocable. Reject, cancel, expiry, policy change, credential revocation, ownership change or permission loss invalidates pending approval. Duplicate submissions must not execute the operation twice.

Approval is not authorization by itself. Immediately before execution, the system must re-resolve the resource and re-check identity, tenant ownership, customer consent, administrator policy, provider capability and live provider permission. A stale or unavailable check fails closed.

## Execution boundary

- The language model may propose an operation but never authorizes it.
- Model-generated IDs, URLs, paths, commands and provider payloads are untrusted input.
- Provider adapters expose narrow typed methods, not arbitrary HTTP or shell execution.
- The adapter must independently validate tenant/resource ownership and provider permission at call time.
- The executor accepts only a validated operation object and a matching, unused approval where required.
- Timeouts, retries and duplicate queue delivery must not cause duplicate state changes. Use idempotency keys or provider-supported operation tracking where available.
- If the policy store, approval store or required audit path is unavailable, state-changing work is denied.

## Audit and privacy

Record the actor, tenant, provider/resource reference, requested operation, policy decision, approval lifecycle and execution outcome. Do not record API keys, session secrets, raw authorization headers or unnecessary customer logs/configuration. Keep tenant-private evidence in its tenant boundary.

## User experience

Ordinary customers see a simple explanation and a clear approve/reject choice. Advanced policy controls, high-impact operations and cross-customer capabilities remain in administrator settings. A Discord message or ordinary chat reply is not an approval channel unless a separately authenticated, replay-resistant interaction is implemented and tested.

## Integration sequence

1. **Implemented in this branch:** typed operation intent, canonical SHA-256 binding (including the required provider capability), provider capability declaration and fail-closed policy evaluator. The evaluator now requires the exact intent and checks its requester, tenant, provider, resource, operation, impact class and capability against fresh authorization context; a state-changing approval must carry the exact intent digest, not a generic boolean.
2. **Implemented in this branch:** durable owner-scoped approval requests with bounded expiry (30 seconds–24 hours), an enforced match between the authenticated approval owner and the intent requester, explicit approve/reject/revoke transitions, atomic exact-digest single-use consumption, and a minimal lifecycle audit. Trust-change invalidation conservatively invalidates all pending/approved requests for an account after policy, consent, credential, ownership or provider-permission changes. Approval payloads reject common secret-bearing fields; provider adapters must use secure secret references rather than storing tokens/passwords in approval records. This storage layer does not execute provider calls; live authorization and provider permission must still be re-checked immediately before execution.
3. **Partially implemented in this branch:** account suspension/reactivation, password changes and recovery resets, plus Pterodactyl credential creation/replacement/revocation now invalidate all outstanding approvals in the same SQLite transaction as the trust change. Admin-only API routes now list, approve/reject and revoke exact game-server endpoint requests with CSRF protection. A browser review interface, provider ownership re-resolution for general operations and the provider execution boundary remain outstanding.
4. Integrate read-only operations without creating unnecessary approval prompts.
5. Integrate narrowly scoped reversible customer actions only after explicit administrator enablement and operation-specific approval.
6. Consider high-impact administrator operations separately; they are not part of the initial customer release.

## Required test scenarios

- Default-deny for missing, malformed or unknown policy facts.
- Cross-tenant resource substitution and guessed/model-generated IDs.
- Customer consent off, paused or revoked.
- Provider credential revoked or provider permission changed after approval.
- Expired, replayed, altered, cancelled and duplicate approvals.
- Policy version changes between approval and execution.
- Concurrent workers attempting the same approval.
- Approval/audit storage unavailable.
- Unsupported provider capability and provider outage.
- No state-changing provider call without a matching approval and fresh authorization.
- No secrets or raw customer content in audit output.

## Related work

- Hosting integration and customer consent: [#58](https://github.com/lcswolf/orinoco-ai/issues/58)
- Provider-neutral adaptive monitoring: [#61](https://github.com/lcswolf/orinoco-ai/issues/61)
- Research-assisted safe configuration changes: [#62](https://github.com/lcswolf/orinoco-ai/issues/62)

## Operator-approved game-server endpoints

Game-server network destinations use a distinct approval intent:
`game_server.endpoint.approve`. The customer account owns the request and its
exact intent digest binds the customer tenant, Pterodactyl server resource,
protocol, transport, canonical IP address and port. Only an active Orinoco
administrator may approve or revoke this operation; the customer cannot
self-authorise a network destination merely by linking a Pterodactyl key.

These endpoint approvals remain in the `approved` state for their bounded
expiry window so repeated read-only status checks can use the same exact
destination. They are not consumed as one-shot actions. A resolver must look
them up by the complete canonical intent digest on every check, and must still
revalidate current provider ownership and permissions. Revocation, expiry,
credential changes and account trust invalidation prevent further use. This
does not authorise arbitrary RCON commands or management actions.


## Discord customer server power actions

The Pterodactyl start/stop/restart workflow uses this approval store rather than implementing a second confirmation system. Each immutable intent binds the linked Orinoco owner, customer tenant, Pterodactyl provider, exact server identifier, canonical operation, required Client API permission, signal and action audit reference. The approval expires after five minutes and can be consumed only once.

Discord slash commands /approve_action and /reject_action are DM-only and resolve the invoking Discord identity to the currently linked Orinoco account before looking up the owner-scoped approval. Immediately before execution, the worker re-fetches the customer's Pterodactyl inventory, checks the same server and permission, verifies the current Panel configuration and administrator setting, evaluates the stored digest, and consumes the approval before sending the single allowlisted provider request.

Changing the Hosting Support module, Panel URL or customer power-action setting invalidates outstanding Pterodactyl power approvals atomically with the settings update. Unlinking Discord also invalidates those pending power approvals. Other provider-neutral approvals, such as Minecraft endpoint approvals, are not affected by those Pterodactyl-specific policy changes. The action audit stores the approval ID so expired and invalidated requests can be reflected as cancelled in the customer and administrator histories.
