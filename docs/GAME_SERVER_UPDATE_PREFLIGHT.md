# Game-server update preflight contract

## Status

This is a read-only contract for deciding whether a proposed update can be
shown to a customer for review. It builds on the strategy registry described
in [GAME_SERVER_UPDATE_STRATEGIES.md](GAME_SERVER_UPDATE_STRATEGIES.md).

A successful result is named `ready_for_customer_review`. It is not an
execution approval and does not perform an update, create a backup, call the
Game Panel, inspect customer files, or contact a release provider.

## Required evidence

The preflight requires a single matched, reviewed strategy and bounded facts
covering:

- Target version, source type, HTTPS provenance, fetch time and expiry.
- A fresh compatibility result with its own HTTPS provenance.
- A fresh timestamp covering the permission, disk-space, backup-capability,
  preservation and rollback precondition checks.
- Verified Game Panel permissions.
- Required and available disk space, measured by an authorised provider.
- A supported backup capability.
- An explicit, verified preservation scope (for example worlds, configs and
  plugins).
- A verified rollback path and a bounded downtime estimate.

Unknown compatibility, stale/expired evidence, insufficient disk space,
missing permissions, unavailable backups, unverified preservation or missing
rollback capability fail closed.

Source URLs are provenance references only. This module does not fetch them.
All evidence must be obtained by the caller through authorised, read-only
adapters and must be scoped to the selected customer server.

## Approval and execution boundary

The preflight does not contain a customer approval field and cannot authorise
execution. A future customer-facing offer must explain the target, provenance,
compatibility, method, preservation scope, backup plan, downtime and rollback
limitations, then obtain explicit approval.

After approval, a separate execution workflow must recheck permissions,
create and verify the actual backup, enforce idempotency, perform the approved
operation, verify the resulting server version/readiness and record an audit
trail. No such execution workflow is implemented by this contract.
