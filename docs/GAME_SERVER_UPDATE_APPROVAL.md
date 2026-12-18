# Game-server update customer approval intent

## Status

This stage connects a successful read-only update preflight to Orinoco's
existing durable approval store. It creates a pending, customer-owned approval
request for one exact high-impact update intent. It does not expose a customer
UI, create a backup, call the Game Panel, execute an update, or consume an
approval.

## Gates before a request is created

The caller must provide trusted, fresh facts. The integration independently
re-runs strategy resolution and preflight, then requires all of the existing
policy engine's gates to pass:

- Authenticated requester matches the active customer account.
- The exact server belongs to the resolved customer tenant.
- The provider is healthy and confirms the required update capability.
- Administrator policy explicitly permits this operation.
- Customer consent is active and required.
- A single reviewed strategy and fresh, compatible preflight exist.

The only expected policy denial at request-creation time is
`approval_required_or_invalid`: the exact customer approval does not exist
yet. Any other denial prevents the request from being stored.

## Immutable approval binding

The request uses `OperationClass.HIGH_IMPACT` and binds the customer, tenant,
provider, exact server resource, operation, required capability and the
current administrator policy version. Its canonical payload records:

- Exact strategy ID/kind/source, workload, software and installation method.
- Verified installed game/software versions and exact Egg UUID where applicable.
- Target version and release provenance/freshness.
- Compatibility result and independent provenance/freshness.
- Disk-space preconditions.
- Preservation and backup scope.
- Explicit requirement to create and verify the backup before execution.
- Rollback method and expected downtime.

The caller supplies the current administrator policy version from trusted
settings; it is included in the immutable digest so later policy changes can
invalidate or mismatch the outstanding request. The existing approval store
provides owner scoping, expiry, exact intent digest,
single-use consumption, revocation and audit events. Secret-bearing payload
fields are rejected by that store.

## Still prohibited

A pending or approved request is not permission to skip execution-time checks.
A future executor must re-resolve ownership and permissions, re-evaluate
administrator policy and customer consent, validate the exact intent digest,
and create **and verify** the declared backup before any mutation. It must
then execute only the allowlisted strategy, verify the resulting server state,
and record an audit outcome. No executor or backup integration is included in
this stage.

High-impact update automation remains disabled unless an administrator has
explicitly enabled the relevant policy and provider capability. This module
does not change administrator settings or deploy anything.
