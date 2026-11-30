# Progressive Investigation

**Status: provider-neutral coordinator, game-server bridge and optional Minecraft Java status transport implemented. Provider resolver wiring, shared multi-worker limits and live staging remain future work.**

## Purpose

Orinoco serves more than game servers. Every integration should prefer the smallest, quickest, safest check that can answer the user's question, then investigate further only when the result or the user's request justifies it.

The guiding rule is:

> **Fast answers by default. Deeper investigation only when needed.**

This is a shared product and engineering principle, not a game-server-only feature.

## Investigation levels

| Level | Name | Behaviour | Typical examples |
|---|---|---|---|
| 0 | Reuse a fresh result | Reuse a recent, tenant-scoped result when its freshness policy permits | Recent server status, cached website availability |
| 1 | Quick check | Run one lightweight, read-only check with a short deadline | Game protocol ping, HTTP HEAD/GET, process heartbeat, local model API tags |
| 2 | Targeted diagnosis | Run only the checks relevant to a failed, degraded or ambiguous result | DNS/TLS detail, Pterodactyl resource metrics, selected service logs, queue depth |
| 3 | Advanced investigation | Use more expensive or privileged read-only diagnostics only when authorised and justified | RCON read commands, bounded log inspection, deeper host diagnostics |

Level 0 is an optimisation, not a substitute for freshness. Level 1 is the default for a new question. Level 2 is conditional. Level 3 may require explicit user intent or administrator/customer permission. State-changing operations are outside these levels and must use the separate approval workflow.

## Shared behaviour

1. **Understand the request.** A direct request for a specific diagnostic may start at the relevant level; do not force a superficial check that cannot answer it.
2. **Check cheaply first.** Prefer a protocol-native or service-native check over a generic network ping. ICMP reachability alone does not establish application health.
3. **Escalate selectively.** Continue only when the result is unhealthy, degraded, unknown, unsupported, or insufficient for the user's question. Select the next check based on the observed failure; do not run every diagnostic by default.
4. **Stop when answered.** A successful quick check should normally end the investigation. Do not open RCON, read logs, inspect processes or query a hosting API merely because those tools exist.
5. **Report uncertainty honestly.** Distinguish healthy, degraded, unhealthy, unknown, timeout, rate-limited, unsupported and permission-denied outcomes where the integration supports them. A rate-limited result must not trigger another probe that would compound the limit. A timeout is not proof that a service is offline.
6. **Explain the evidence.** Report what was checked, when it was checked, the result and whether further checks were performed. Label cached or stale results clearly.
7. **Keep actions separate.** Investigation is read-only. Restart, stop, start, configuration changes and other mutations require their own ownership checks, approval, audit and post-action verification.

## Resource and privacy budgets

Every check adapter must declare or enforce:

- A short connection/read deadline and a bounded total execution time.
- A maximum response size and bounded parsing.
- Per-target and per-tenant rate limits, plus global concurrency limits.
- A bounded queue with overload behaviour; do not create unbounded background work.
- A cache policy with explicit freshness and invalidation rules. Cache keys must include the tenant/owner scope and resource identity so one customer's result can never be served to another.
- Safe, structured outcomes. Do not pass raw logs, provider payloads, credentials, session tokens, private messages or arbitrary server-supplied text into the model.
- Cancellation and cleanup when a request times out or the user no longer needs the result.

Defaults should be conservative and configurable by administrators. A module must not bypass the shared limits with its own uncontrolled polling loop.

## Cross-product examples

| Area | Level 1 quick check | Level 2 targeted diagnosis | Level 3 advanced read-only |
|---|---|---|---|
| Game servers | Native game query (Minecraft Server List Ping, Bedrock query, Valve A2S where supported) | Hosting status/resources, query-specific detail | Approved read-only RCON |
| Web hosting | HTTP response and latency | DNS, TLS, selected service/hosting metrics | Bounded, permission-scoped logs |
| Websites | Availability and response code | Redirect chain, certificate and performance checks | Targeted configuration inspection where authorised |
| Linux VPS | Agent heartbeat and basic resource snapshot | Selected process/service and disk checks | Bounded journal/log diagnostics |
| Discord | Bot/API connectivity and worker heartbeat | Gateway events, configured permission checks | Detailed diagnostics with secrets redacted |
| Local AI | Local model API availability | Model presence, queue and inference performance | Controlled model/runtime diagnostics |
| Storage | Capacity and mount availability | Filesystem and backup status | Deeper integrity checks in a maintenance window |

These are examples, not claims that every check or adapter is implemented.

## Game-server first check

For game servers, use the game protocol rather than relying only on ICMP:

- Minecraft Java: Server List Ping.
- Minecraft Bedrock: supported RakNet-based discovery/query.
- Rust and other compatible games: Valve A2S query.
- If no safe query protocol is available, say so and use an authorised hosting-provider status check where possible.

The optional Minecraft Java Server List Ping transport now exists as a read-only adapter. It is disabled by default and requires a provider-owned resolver to return a tenant/resource-scoped, operator-approved endpoint. It validates DNS answers, pins the selected numeric IP, applies bounded timeouts/response sizes and per-client concurrency/per-target rate limits, and returns only player counts plus query-responsive state. The coordinator maps timeout to `timed_out`, unreachable to `unknown`, unapproved endpoints to `permission_denied`, and rate limiting to `rate_limited`; rate limiting and permission denial stop escalation rather than triggering another probe.

Targets must come from an operator-approved, customer-owned server reference. Never accept arbitrary hostnames, IP addresses or ports from chat or model output. Network transports must validate DNS results and reject loopback, link-local, private-network and other disallowed destinations under the approved endpoint policy, including DNS rebinding protections. Do not scan adjacent ports or probe arbitrary endpoints.

A failed game query may mean timeout, filtering, query disabled, protocol mismatch or service failure. Do not report the server as stopped unless a trustworthy source establishes that state.

## Separation from health monitoring

Progressive Investigation answers a user's question about a particular service or resource. Self-health monitoring observes Orinoco's own application, workers and dependencies over time. They may share safe check primitives, deadlines, rate limits and result types, but they have different scheduling, retention, visibility and alerting requirements.

The existing `orinoco.health` module is a pure health-observation aggregation contract. It is not a general investigation runner and must not become a place for network I/O.

## Implementation sequence

1. Define a provider-neutral check/result contract and explicit, static adapter registry.
2. Implement a small orchestration policy for cache lookup, deadlines, escalation conditions, cancellation and bounded concurrency.
3. Integrate one quick check at a time, starting with game protocol queries and existing local diagnostics.
4. Add tenant-scoped caching and administrator-visible limits/metrics.
5. Add targeted deeper checks behind explicit capabilities and permissions.
6. Add tests proving quick success does not trigger deeper checks, timeout does not imply offline, cache isolation holds, and no investigation path performs mutations.

## Acceptance criteria

- A healthy Level 1 result ends an automatic investigation without invoking Level 2 or Level 3.
- Degraded, unhealthy, unknown and unsupported results can select only the relevant permitted next check.
- A direct request for a specific deeper diagnostic can select that check without unrelated probes.
- Every check obeys time, size, rate, concurrency and queue bounds.
- Cancellation and timeout do not leave orphaned tasks or sockets.
- Cache entries cannot cross customer/user boundaries and are never presented as fresher than they are.
- Raw provider payloads, secrets, private customer data and arbitrary free-form text are excluded from model-facing results and logs.
- Permission denial prevents the check; no fallback leaks private details into a public channel.
- No check invokes a state-changing operation.
- Tests use mocks and local fixtures only; no customer or production servers are contacted.

## Related architecture

- [Self-health monitoring](SELF_HEALTH.md)
- [Game-server connectivity](GAME_SERVER_CONNECTIVITY.md)
- [Architecture and deployment](ARCHITECTURE.md)


## Current implementation status

The first provider-neutral coordinator foundation is now present in `orinoco.investigation`:

- `CheckContext` carries bounded tenant and resource identifiers.
- `CheckResult` restricts statuses and freezes a small set of scalar, bounded details; provider exceptions are never copied into results.
- `CheckSpec` explicitly registers a named read-only check, its level, escalation statuses and optional cache TTL.
- `InvestigationCoordinator` runs checks with a deadline, bounded concurrent execution and a bounded admission queue. It starts at Level 1 by default, stops after a sufficient result, and only escalates for configured statuses.
- `orinoco.game_servers.investigation.game_server_status_check` adapts an authorised game-server adapter into a Level 1 check. It verifies tenant/resource scope before calling the adapter, respects declared status capability, maps known states to shared outcomes and forwards only bounded player counts.
- Cache keys include tenant, resource and check identity. Timed-out, unknown and permission-denied outcomes are not cached.
- An explicitly requested registered check can be run directly, but only up to the caller-supplied authorised maximum level.
- Cancellation is propagated so the caller can stop work; provider exception text is discarded.

This is an orchestration primitive, not a production-ready scheduler or a network security boundary. Integrations still need to enforce their own endpoint validation, ownership checks, provider-specific response limits, per-tenant/per-target rate limits and audit policy before registering a check. Cache invalidation must be called when the underlying target/configuration changes. The in-memory cache is process-local and is not shared across workers. These constraints must be addressed before production integrations rely on it.

The new tests cover quick-success short-circuiting, selective escalation, quick-only ceilings, explicit authorised diagnostics, timeout classification, exception sanitisation, tenant/resource cache isolation, expiry, immutable result details and queue saturation. GitHub Actions is the authoritative test environment; no production server is contacted.


The shared game-server bridge itself opens no sockets. The separate Minecraft Java adapter supplies the first optional, bounded query transport; no Bedrock, A2S or RCON network transport is implied. Fake-adapter and fake-stream tests verify scope denial, capability handling, DNS/IP safety, timeout and rate-limit classification, minimal result details and short-lived cache reuse.
