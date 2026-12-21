# Adaptive Monitoring and Diagnostic Consent

## Purpose

Orinoco should monitor game servers efficiently while healthy, increase diagnostic depth when evidence indicates a fault, and stop elevated collection when it is no longer justified or authorised. Customer workloads take priority over optional diagnostics.

This document defines the first policy contract for issues #451–#453. It is a design baseline, not a claim that the workflow is implemented.

## Monitoring modes

### Baseline

- Default heartbeat: every 5 minutes per server, with scheduling jitter.
- Keep compact health snapshots for 7 days.
- Do not copy full console or container logs into routine heartbeat records.
- Store compact error counters/fingerprints and references to bounded diagnostic evidence.
- Baseline health checks continue whether or not Proactive Management is enabled.

### Proactive Management enabled

- Proposed normal proactive heartbeat: every 1 minute, with jitter and hard per-node concurrency/resource limits.
- Compact snapshot retention: 3 days (staff-configurable within the agreed 2–3 day range).
- May run additional lightweight checks and anomaly detection.
- Detailed file, log and container evidence collection always requires explicit customer owner consent; workflows that require staff authorisation need a separate active staff grant as well.
- The scheduler must back off when a node is under resource pressure.

### Incident investigation

- Escalate from stable to degraded/investigating only on configured evidence and confidence rules; a single optional-source failure must not trigger an unbounded collection.
- Use short-lived, policy-defined sampling profiles. All intervals, durations, bytes, concurrency and collection time are hard-capped outside AI control.
- Collect only evidence relevant to the fault window, using allowlisted read-only collectors.
- Deduplicate unchanged evidence and avoid repeatedly retrieving large files.
- Record the reason, signals, source timestamps and policy profile for every escalation.

## Authorisation

Detailed monitoring requires customer consent. Staff authorisation is a separate additional control, never an alternative consent route:

1. **Server owner:** send a private Discord DM to the freshly verified owner of the exact Panel account/server. Explain the detected issue, proposed diagnostic categories, expected resource impact and expiry. Offer approve, decline, or request staff help. If DM delivery fails, do not fall back to a public channel and do not start enhanced collection.
2. **Authorised staff:** an active administrator may approve a specific investigation scope only after valid owner consent exists for the same tenant/server and categories. Staff scope cannot exceed the owner's categories or expiry. Staff demotion, owner revocation, owner consent replacement or expiry invalidates the dependent staff authorisation.

No optional elevated file/log/container collection begins without valid owner consent. Where the policy marks a collector action as staff-authorised, a separate matching staff grant is also required. A short, policy-capped lightweight anomaly confirmation may run automatically. Critical baseline monitoring always continues.

### Approval record

Persist customer consent and staff authorisation as distinct records, each with its own actor, role and audit lifecycle. Every record must capture:

- Approver identity and role (owner consent or staff authorisation).
- Tenant, server, node and incident identifiers.
- Explicit diagnostic categories and collector profile.
- Reason and incident reference.
- Start time, expiry time and maximum duration.
- Resource/byte/concurrency limits.
- Notification status and any policy exception reason.
- Revocation, expiry and stop reason.

Approval is scoped, time-limited and revocable. The AI cannot create, broaden, renew or extend an approval.

## Maximum duration and expiry

- Maximum approval duration: 7 days.
- The owner may select a shorter consent period; any staff authorisation must expire no later than the owner consent.
- No silent renewal. A fresh approval is required to continue.
- At expiry or revocation, elevated collection stops automatically and the scheduler returns to baseline.
- If the fault remains unresolved, retain the incident state and compact permitted summary, then offer staff escalation or a new approval. Do not continue elevated collection indefinitely.
- A single configurable reminder near expiry is permitted; repeated nagging is not.

## Resource fairness

- Customer workloads and essential platform health have priority over optional diagnostics.
- Enforce per-node CPU, network, storage, concurrency and diagnostic-byte budgets.
- Apply fair scheduling across tenants and servers.
- Refuse, defer or reduce optional collection when a node is under pressure.
- Persistent incidents must not cause runaway polling: use cooldowns, backoff, deduplication and per-incident quotas.
- Hard caps are enforced by the scheduler/collector, not by AI-generated decisions.

## Recovery and return to baseline

Recovery requires multiple consecutive successful checks across the signals relevant to the incident. One successful ping is not enough when the fault involved container state, application health or host pressure. Stale, contradictory or missing evidence must remain unknown/degraded rather than being treated as healthy.

After recovery is verified:

1. Reduce sampling gradually with hysteresis/cooldown.
2. Stop elevated file/log/container collection.
3. Return to the configured baseline cadence.
4. Record a compact incident summary, evidence references and whether the suggested fix was independently verified.

A suggested fix is not a verified fix until a subsequent check confirms the expected outcome.

## Data minimisation and retention

- Heartbeat snapshots are compact, versioned records.
- Routine snapshots do not contain full logs or file contents.
- Raw diagnostic excerpts are bounded, redacted, access-controlled and short-lived.
- Apply configured expiry and storage quotas to snapshots and diagnostic artefacts.
- Preserve only incident summaries and evidence references under the separately defined support/audit retention policy.
- Never collect secrets, unrelated tenant data, unrestricted host paths, player content or process command lines as a side effect of diagnostics.

## State model

`STABLE -> SUSPECTED -> INVESTIGATING -> RECOVERY_CHECK -> STABLE`

Additional terminal/holding states:

- `AWAITING_OWNER_APPROVAL`
- `AWAITING_STAFF_APPROVAL`
- `DECLINED`
- `EXPIRED`
- `DEFERRED_RESOURCE_PRESSURE`
- `ESCALATED_TO_STAFF`

State transitions must be durable, idempotent and auditable. Duplicate alerts or Discord delivery retries must not create duplicate approvals or parallel collectors.

## Security boundaries

- Panel API permissions are respected; no permission bypass or silent privilege escalation.
- Host file access uses approved per-game/per-server profiles only.
- Container diagnostics use fixed read-only operations and trusted server-to-container mappings; no arbitrary Docker socket access from Orinoco.
- No arbitrary shell, container exec/attach/control, file modification, server restart or remediation in this diagnostic workflow.
- Tenant/server scope is checked at request time and again at the collector boundary.
- DM failure never falls back to a public channel.
- Staff authorisations are role-checked, scoped to an existing owner consent, and audited separately.

## Acceptance tests

- Baseline cadence and seven-day retention.
- Proactive cadence and three-day retention.
- Jitter, fair scheduling and resource-pressure deferral.
- Owner DM approval, decline, unavailable DM and duplicate delivery.
- Staff authorisation without owner consent, category/expiry mismatch, staff demotion, and policy-required dual approval.
- Scope tampering, expiry, revocation and attempted renewal without fresh approval.
- Hard byte/time/concurrency quotas under persistent faults.
- Recovery requires consecutive relevant checks; one successful ping is insufficient.
- Elevated collection stops at expiry even when the incident remains open.
- Raw evidence is redacted, bounded and expired; summaries follow their separate retention policy.
- No diagnostic path can execute commands or change customer servers.

## Related GitHub issues

- #445 Host worker time-series telemetry
- #446 Correlate host telemetry with game-server diagnostics
- #447 Constrained host-side diagnostic files
- #448 Game Panel API capability audit
- #449 Read-only container runtime diagnostics
- #450 Unified multi-source game-server diagnosis
- #451 Heartbeat snapshots and retention
- #452 Adaptive incident-driven monitoring
- #453 Owner consent and staff-authorised detailed monitoring
