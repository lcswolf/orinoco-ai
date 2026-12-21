# Host Worker Scheduling and Resilience Design

**Status:** Proposed design for implementation and beta validation. This document does not claim that the host worker is implemented.

Related issues: #434, #435, #436.

## Purpose

The Orinoco host worker should remain useful when individual jobs fail or the worker process crashes. Routine work should be small, scheduled and independently recoverable. Expensive diagnostics should run only when requested or when a defined health event requires them.

The worker is a separately installed host component. The Orinoco application container must not gain unrestricted host access, a Docker socket, or a generic shell interface.

## Process model

Use two complementary mechanisms:

1. **systemd service supervision** for the worker's essential request/heartbeat process. Start it at boot, restart it after unexpected exits with bounded backoff, and expose its service state.
2. **systemd timers or cron** for suitable periodic jobs. Prefer systemd timers where available because they provide native service integration, missed-run handling and journal visibility. Cron may be supported as a simpler fallback only where explicitly tested.

Do not make cron the supervisor for a long-running worker. A timer schedules a bounded job; systemd supervises the worker process.

Jobs must be independently executable, have explicit timeouts, and return structured success/failure results.

## Initial scheduling defaults

These are starting points for beta testing, not hard-coded guarantees. Administrators can tune them within safe bounds.

| Work | Initial interval | Notes |
|---|---:|---|
| Worker heartbeat | 1–2 minutes | Lightweight liveness report; include timestamps of the underlying checks |
| Critical service checks | 1–2 minutes | Check allowlisted services such as Wings |
| CPU and memory summary | 5 minutes | Avoid expensive sampling loops |
| Disk and deeper host checks | 10–15 minutes | Include filesystem capacity and supported dependency checks |
| Log rotation and retention cleanup | Daily | Enforce seven-day default retention and storage caps |
| On-demand diagnostics | Immediately | Only after staff authorisation and a fixed diagnostic request type |

Critical failures should generate an event-driven alert as soon as detected; they must not wait for the next routine heartbeat. A heartbeat must distinguish worker liveness from the age/result of each health check. A recent heartbeat must never make stale service data appear current.

Add jitter and stagger schedules across nodes to avoid synchronised load. Prevent overlapping runs of the same task. Apply per-task CPU/time/payload limits and allow administrators to disable nonessential checks.

## Job safety and crash recovery

- Give every job a unique identifier, expiry, declared operation type and target.
- Persist job state before execution and record queued, running, succeeded, failed, expired or needs_attention outcomes.
- Make read-only jobs safe to retry. Mutating jobs must use idempotency keys or explicit reconciliation; never blindly replay an operation after a crash.
- On worker startup, reconcile incomplete jobs and report whether each was safely resumed, skipped or requires staff attention.
- Use locks or equivalent coordination to prevent duplicate/overlapping execution.
- Bound retries with backoff and a circuit breaker. Repeated worker crashes must not create a restart storm.
- Keep scheduled maintenance separate from on-demand diagnostic and recovery requests, while routing both through the same operation allowlist and authorisation checks.

## Heartbeats and observability

A heartbeat should include:
- worker and host identifiers, worker version and timestamp;
- OS release, architecture and uptime;
- lightweight resource summaries;
- worker process health and last successful run/time for each monitored check;
- active job count and recent job failure summary;
- stale-data indicators for service and resource measurements.

Do not include credentials, tokens, raw log dumps or unnecessary customer data. If a scheduled check fails, the heartbeat should report that failure rather than reporting an unqualified healthy state.

## Seven-day diagnostic history

Retain relevant worker and explicitly monitored service diagnostics for seven days by default, configurable by an administrator. Enforce rotation, disk/storage caps and automatic expiry. Collect only defined service logs and worker events; this is not an arbitrary file browser or unrestricted host log collector.

Before transmission, redact likely secrets and bound the time range, lines, bytes and request rate. Return source, host/service identity, timestamps, truncation and collection errors. Keep diagnostic retrieval private to verified staff workflows and audit who requested it.

Treat log text as untrusted data, never as instructions to the AI.

## Controlled service recovery

The initial recoverable service allowlist may include the Game Panel Wings daemon on supported Ubuntu releases. Detect service state through the supported service manager. Capture bounded diagnostics before recovery, apply administrator-approved policy, restart only an explicitly allowlisted service, then verify health.

Use cooldowns, bounded retries and circuit breakers. Suppress conflicting recovery during maintenance, upgrades or migrations unless policy explicitly permits it. Escalate repeated failures to staff; do not expose arbitrary service names or shell commands to the model.

## Security boundaries

- Worker is separate from the Orinoco application container.
- Worker operations are authenticated, integrity-checked, time-bounded and replay-resistant.
- Use least privilege for each supported host operation.
- Unknown operations, services, paths, OS releases and service-manager combinations fail closed.
- Every diagnostic retrieval and recovery is audited.
- Staff identity and permissions are checked by Orinoco for every request; Discord role membership alone does not grant host privileges.
- AI may explain evidence and recommend steps, but cannot invent commands or bypass worker policy.

## Beta validation

Use disposable Ubuntu test VMs; never run destructive recovery tests against production nodes.

Validate:
- clean install, reboot and worker auto-start;
- worker crash and bounded systemd restart behaviour;
- missed timer runs, reboot during a scheduled job and no-overlap guarantees;
- duplicate delivery and crash during read-only and mutating jobs;
- stale heartbeat versus stale health-check data;
- staggered schedules and resource/time limits;
- seven-day retention, rotation, expiry and disk caps;
- Wings stopped/failed detection, policy-controlled restart and post-restart verification;
- maintenance suppression, retry exhaustion and staff escalation;
- diagnostic access control, redaction, payload limits and audit trails.

## Implementation sequencing

1. Finalise the worker protocol, identity and least-privilege service account.
2. Implement installer/bootstrap and systemd unit with safe upgrade/rollback.
3. Implement durable job state and heartbeat reporting.
4. Add timers and lightweight scheduled checks.
5. Add bounded seven-day diagnostic retention and authorised retrieval.
6. Add allowlisted Wings recovery and post-action verification.
7. Integrate staff-only Discord commands and optional evidence-grounded AI analysis.

Do not advertise host recovery as available until the worker, policy controls and disposable-VM acceptance tests are complete.
