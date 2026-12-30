# Shared Operations Foundation

## Purpose

Orinoco features must report health, incidents, evidence and recovery through one consistent operational model. This document defines the integration contract for the existing health, watchdog, event, diagnostics and alert foundations. It is intentionally additive: it does not replace existing modules or change beta runtime behaviour.

## Existing implementation to reuse

- `orinoco/health.py`: bounded observations, freshness validation and aggregate health state.
- `orinoco/health_watchdog.py`: separately supervised, low-overhead process checks and bounded resource history.
- `orinoco/events.py`: fixed event catalogue and allowlisted metadata.
- `orinoco/health_alerts.py`: fixed component mapping and alert open/recovery transitions.
- `orinoco/diagnostics.py`: read-only checks and safe runtime/configuration summary.
- Existing operational alert persistence in `orinoco.db`.

New work must extend these contracts. Do not introduce a parallel alert table, event bus, health registry or diagnostics collector without documenting why the existing foundation cannot support the requirement.

## Canonical component identity

Every monitored component uses a stable, provider-neutral identifier:

- `core.web`
- `core.database`
- `core.scheduler`
- `core.model`
- `worker.discord`
- `worker.backup_scheduler`
- `provider.pterodactyl`
- `host_worker.<opaque-host-id>`
- `game_server.<opaque-server-id>`

Identifiers are internal references. Customer-facing output must resolve names only after tenant and ownership checks. Never accept a model-generated identifier as authority.

A component registration declares:
- stable ID and display label;
- component type and owning module;
- installed/available version where applicable;
- declared dependencies and supported capabilities;
- health probe contract and timeout;
- evidence allowlist and maximum payload;
- owner/tenant scope and retention policy;
- supported safe actions, if any (read-only by default).

Registration is static trusted application code in the initial implementation. The Admin UI must not download or execute arbitrary module code.

## Observation contract

Each observation contains:
- component ID;
- state: `healthy`, `degraded`, `unhealthy` or `unknown`;
- observation timestamp and source timestamp;
- freshness and source;
- bounded numeric measurements or fixed diagnostic codes;
- correlation ID and evidence references where available.

Rules:
1. Missing, denied, stale, timed-out or unsupported data is `unknown` or `degraded`, never silently healthy.
2. A provider outage must be distinguishable from an individual game-server incident.
3. Probes are bounded by timeout, payload, concurrency and retry budgets.
4. Lightweight checks run routinely; log/file collection is anomaly-triggered or explicitly requested.
5. Monitoring is read-only. Health signals never authorize a mutation.

## Event and incident lifecycle

Use the existing event catalogue for stable operational events. Add event codes deliberately and attach only allowlisted metadata. Do not put secrets, prompts, private messages, raw customer logs or document contents in event metadata.

An incident has:
- stable incident reference and deduplication key;
- tenant/resource scope;
- severity and confidence;
- first-seen, last-seen and next-check timestamps;
- current state: open, investigating, monitoring-recovery, resolved or suppressed;
- component observations and evidence references;
- suggested action, separately recorded from any applied action;
- resolution evidence and actor where applicable.

Repeated observations update one incident rather than flooding the administrator. Recovery requires consecutive relevant healthy observations or a configured stable window; one successful ping must not close a multi-signal incident.

## Administrator alert experience

For an actionable incident:
1. Send the configured administrator a concise private Discord DM with severity, component, short summary and incident reference.
2. Show the same incident in the private Admin UI with timestamps, source status, evidence, recent events and next steps.
3. Provide **More details** to open the evidence/history view.
4. Provide **Troubleshoot** to open Orinoco with the incident reference and authorised context already attached.
5. Keep both actions linked to the same incident record.

Apply severity-aware deduplication, cooldowns and rate limits. Never send customer data or private diagnostics to a public Discord channel. A notification is not an approval.

## Investigation and approvals

Troubleshooting starts with existing read-only evidence. Orinoco may explain likely causes and propose the next safe check. It must distinguish observed facts from hypotheses and show evidence timestamps.

Detailed customer diagnostics require valid customer consent. Privileged host operations require explicit administrator approval through the shared approval engine, fresh authorisation and a narrowly scoped operation. Approval must bind to the exact target and operation; it cannot be inferred from a Discord message, AI plan or alert acknowledgement.

## Admin UI presentation

Keep the default view simple:
- component name;
- clear state;
- last checked / freshness;
- short explanation;
- one relevant next step.

Advanced details (event history, raw bounded evidence, dependency chain, versions and diagnostic references) open on demand. Use the same terminology and status colours across all modules. Do not show a green state when evidence is stale or unavailable.

## Delivery slices

### Slice A — beta-safe integration
- Keep current beta-critical code and release gates independent.
- Reuse existing health and event primitives.
- Add contract tests for unknown/stale/denied observations and alert deduplication/recovery.
- Do not enable new customer monitoring by default.

### Slice B — shared component registry
- Add static manifests and dependency validation.
- Expose desired versus observed module state.
- Fail a module closed without taking down unrelated modules.
- Preserve settings and customer data when a module is disabled.

### Slice C — incident centre
- Persist incident lifecycle and evidence references.
- Add admin UI detail and troubleshooting handoff.
- Add private Discord DM routing with rate limits and safe payloads.

### Slice D — hosting and game-server monitoring
- Reuse the provider-neutral scheduler and observation contract.
- Stagger checks, enforce fair budgets and adapt cadence under load.
- Keep deep diagnostics consent-gated and state-changing operations approval-gated.

## Acceptance checklist

- [ ] One canonical component identity is used across health, events, alerts and diagnostics.
- [ ] Stale/unknown/denied observations cannot be rendered as healthy.
- [ ] Duplicate observations update an incident and do not create alert storms.
- [ ] Recovery requires stable evidence and records the resolution.
- [ ] Admin DM and Admin UI refer to the same incident ID.
- [ ] Troubleshooting receives only authorised evidence for that incident.
- [ ] Tenant isolation is tested for every evidence lookup and action.
- [ ] Monitoring cannot call state-changing provider or host operations.
- [ ] Support bundles and logs use allowlists and secret/content redaction.
- [ ] Optional module failure cannot disable core or unrelated modules.
- [ ] Beta release checks remain independent of unfinished future slices.
