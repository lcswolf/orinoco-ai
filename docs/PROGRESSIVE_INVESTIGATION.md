# Progressive Investigation

**Status: provider-neutral coordinator and first game-server status bridge implemented. Concrete network transports and live staging remain future work.**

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
5. **Report uncertainty honestly.** Distinguish healthy, degraded, unhealthy, unknown, timeout, unsupported and permission-denied outcomes where the integration supports them. A timeout is not proof that a service is offline.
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


The game-server bridge is an adapter seam only: it opens no sockets and does not supply a concrete Minecraft, Bedrock, A2S or RCON transport. Fake-adapter tests verify scope denial, capability handling, safe state mapping, minimal result details and short-lived cache reuse.


## Bot-first, AI-on-demand runtime routing

Orinoco is a Discord/application bot with an AI specialist behind it. The model is not the default execution engine for every interaction. Deterministic application code owns routine work; local inference is an optional, bounded capability invoked only when language understanding, synthesis or deeper reasoning materially improves the result.

### Default routing ladder

1. **Deterministic handler:** route slash commands, buttons and modals; perform identity, guild-scope and permission checks; apply moderation policy; format routine responses. These paths must not call the model.
2. **Exact approved answer:** check command help, exact FAQs, known playbooks and fresh cached facts. A valid hit returns immediately without inference.
3. **High-confidence local retrieval:** retrieve a small number of approved, current, tenant-safe knowledge entries. Return directly when the answer is sufficiently grounded.
4. **Lightweight AI assistance:** invoke the local model for novel natural-language questions, language matching, concise synthesis or interpretation that cannot safely be handled by a deterministic response.
5. **Deeper reasoning:** escalate only for ambiguous, multi-step or evidence-heavy requests, or when the customer explicitly asks for a deeper explanation. Apply the adaptive effort ceiling and resource-pressure policy from the adaptive reasoning design.

Do not add a second model call merely to classify request complexity. Use cheap deterministic signals, route metadata and the existing request context.

### Keep the bot independent of inference

The following must remain available when Ollama is stopped, slow or overloaded:

- Discord command registration and routing, help menus and welcome/onboarding flows.
- Guild and user identity resolution, role/permission enforcement and moderation rules.
- Routine server status, scheduled status posts, polling, alerts and provider API operations.
- Exact FAQ/cache answers, safe deterministic playbooks and response formatting.
- Queue admission, cancellation, rate limiting, audit and health reporting.

The model must never decide whether a user is authorised. Permission checks happen in trusted application code, server-side, for every interaction and again immediately before sensitive data access or an action.

### Inference budget and back-pressure

- Use bounded global and per-guild queues, concurrency, request deadlines, context sizes and output-token budgets.
- Deduplicate equivalent in-flight work where safe; do not start repeated inference for duplicate Discord deliveries.
- Prioritise interactive customer support over background refreshes, summaries and knowledge maintenance.
- Under CPU or memory pressure, reduce effort, defer or reject non-essential AI work with a clear retry/fallback response. Keep deterministic bot operations responsive.
- Recover gradually after sustained pressure; avoid oscillating between full speed and overload.
- Pass only the minimum relevant, redacted, guild/customer-scoped evidence to the model. Never attach unrelated chat history or another guild's data by default.
- Cache only reusable, non-personal results with explicit provenance, tenant scope and expiry. Never share customer-specific answers, logs, account data or server snapshots as public knowledge.
- If inference fails, return the best available deterministic guidance or a clear handoff; never fabricate an AI answer.

### Observability

Expose aggregate, privacy-safe measurements to the private Admin UI: route counts, FAQ/cache hits, model calls avoided, inference reason category, queue wait, latency, token/context budget, timeout/fallback counts and resource-pressure downgrades. Do not expose prompts, private reasoning, credentials or unnecessary customer conversation content.

### Verification requirements

- Mocked tests prove routine commands, permissions, moderation and exact FAQ/cache hits do not invoke the model.
- Routing tests prove only designated routes invoke inference and that deep reasoning is bounded by administrator limits.
- Failure tests cover model unavailable, timeout, queue saturation, cancellation and recovery.
- Load tests show deterministic bot interactions remain responsive while inference is saturated and background work backs off.
- Privacy tests prove the model receives only minimal redacted context and that cache/retrieval results cannot cross guild or customer boundaries.
- No production Discord guild or customer server is contacted in CI.

This is the runtime implementation counterpart to the local knowledge fast path in #339 and adaptive reasoning limits in #335. It also applies to the multi-guild command and community work in #418 and #419.
