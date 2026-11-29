# Orinoco Self-Health Monitoring

**Status: design contract; implementation has not started.**  
**Tracking:** [#65](https://github.com/lcswolf/orinoco-ai/issues/65)

## Purpose

Orinoco must be able to detect failures in its own application, workers and dependencies. A monitor that depends entirely on the component it monitors cannot reliably report total failure, so an independent heartbeat/watchdog is part of the design.

## Health dimensions

Keep these states distinct:

- **Liveness:** is the process alive?
- **Readiness:** can the service safely accept the work it advertises?
- **Degraded:** is it running but missing a dependency or operating with reduced capability?
- **Unhealthy:** is the service unable to perform its required role?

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
