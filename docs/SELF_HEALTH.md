# Orinoco Self-Health Monitoring

**Status: partial foundation implemented; active monitoring and an independent watchdog are not implemented.**

The repository now contains a provider-neutral health aggregation contract in `orinoco/health.py`. It accepts bounded, timestamped component observations, rejects malformed or stale observations as unknown, limits output to 100 components, and emits only allowlisted component names, states and timestamps. It does not perform monitoring, schedule checks, collect heartbeats, poll dependencies or send alerts.

## Purpose

Orinoco should detect failures in its own application, workers and dependencies. A monitor that depends entirely on the component it monitors cannot reliably report total failure, so an independent heartbeat/watchdog remains part of the design.

## Implemented foundation

The current `aggregate_health` helper:

- maps pass/healthy, warning/degraded and fail/unhealthy source states to a small public state vocabulary;
- requires timezone-aware ISO-8601 observation timestamps;
- marks invalid, future-dated or older-than-120-second observations as unknown by default;
- reports an overall healthy, degraded, unhealthy or unknown state;
- treats any known unhealthy component as unhealthy, even if another component is unknown;
- marks truncated component lists as degraded;
- caps output at 100 components and discards untrusted summaries, exception text, credentials and arbitrary metadata.

Automated tests cover these rules, malformed observations, freshness, truncation and metadata filtering. This is an aggregation contract only; no production caller currently supplies a live observation stream.

## Health dimensions

Keep these states distinct:

- **Liveness:** is the process alive?
- **Readiness:** can the service safely accept the work it advertises?
- **Degraded:** is it running but missing a dependency or operating with reduced capability?
- **Unhealthy:** is the service unable to perform its required role?
- **Unknown:** is there no valid, sufficiently recent observation?

A successful liveness response must not imply that model inference, the scheduler, the database or Discord is healthy.

## Components to observe

Where enabled, collect bounded health signals for:

- FastAPI application and database connectivity;
- local model runtime and inference readiness;
- scheduler heartbeat, queue depth, oldest queued-job age and scheduler lag;
- worker heartbeat, restart count, last success and repeated failures;
- Discord gateway/worker connectivity;
- hosting-provider adapter availability and latency;
- backup scheduler and last verified backup result;
- process/container CPU and memory, disk headroom and relevant cgroup limits.

Do not collect customer message contents, raw console logs, API keys or session secrets as health telemetry.

## Independent watchdog

- A lightweight heartbeat must be emitted by the scheduler and critical workers.
- An external host-level check or separate watchdog must detect missed heartbeats and total application unavailability.
- The watchdog must not rely on the main application database/API to deliver its own failure signal.
- Document the limits of each monitoring layer and what remains undetectable if the whole VPS or network is unavailable.

## Safe degraded operation

- If authorization, approval, audit or required persistence is unavailable, deny state-changing operations.
- Preserve safe read-only status where its dependencies remain healthy.
- Stop accepting work that cannot be durably queued or safely authorized.
- Report stale telemetry explicitly; never present an old successful check as current.
- Recovery should require successful checks over a defined stability window for flapping dependencies.

## Alerts and dashboard

Administrator-only by default. Alerts should be configurable, private, deduplicated and rate-limited. Show component, state, first/last observed time, last successful heartbeat, impact and recovery status. Do not expose internal diagnostics or customer data to public Discord channels.

## Acceptance tests

- Simulate process/worker death, queue stall, database/model/provider outage, disk pressure and restart loops.
- Distinguish liveness, readiness and degraded state.
- Prove that an independent watchdog detects a missed main-service heartbeat.
- Verify stale-data labels and recovery stability windows.
- Verify alert deduplication and private destinations.
- Verify degraded authorization/audit dependencies block state-changing operations.
- Verify health checks never trigger customer server mutations.

## Related work

- Adaptive scheduler and incident core: [#61](https://github.com/lcswolf/orinoco-ai/issues/61)
- Shared approval/permissions engine: [#63](https://github.com/lcswolf/orinoco-ai/issues/63)
- Health aggregation contract: [#76](https://github.com/lcswolf/orinoco-ai/pull/76)
