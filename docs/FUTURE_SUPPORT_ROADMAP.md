# Future Support and Operations Roadmap

This roadmap records the next product directions for Orinoco. It extends the existing architecture and implemented capabilities; it is not a proposal to rebuild the application.

## Principles

- Keep features modular, administrator-controlled and clearly labelled BETA/Experimental while being evaluated.
- Reuse existing services, capability registry, knowledge base, monitoring workers and customer-scoped Game Panel access. Do not create parallel registries or duplicate subsystems.
- Prefer deterministic, read-only checks and approved knowledge for routine work. Use the local model for language interpretation, ambiguity, multi-step reasoning and explanation.
- Any state-changing operation must use a typed, validated capability, recheck customer/server scope and permissions at execution, request confirmation where appropriate, audit the action and verify its outcome. Never execute free-form model-generated shell or console text.
- Preserve Welsh and English as first-class languages. Voice listening, when introduced, must require explicit activation.
- Measure latency, model calls avoided, resource use, successful diagnoses and false positives before claiming improvements.

## Product directions

### 1. Guided troubleshooting technician
Build a customer-consented, read-only diagnostic workflow that gathers relevant server status, resource signals and recent sanitised diagnostics; checks approved knowledge and known issues; then returns evidence, likely causes, confidence and next steps. Keep repair actions separate and require the existing permission/confirmation controls.

### 2. Customer server health centre
Extend existing customer-consented monitoring and the in-app inbox with a clear per-server health summary: availability, CPU/RAM/storage where available, recent incidents, crash/restart signals and backup state where that data is genuinely exposed. Make freshness and unavailable measurements explicit. Avoid duplicating the existing monitoring scheduler.

### 3. Curated support knowledge
Continue the existing knowledge-base work: privacy-safe candidate FAQ suggestions, admin review, trusted-source refresh/priority/TTL, freshness indicators and confirmed-resolution capture. Only approved, current entries should be used as authoritative answers. Never turn private customer conversations or logs into shared knowledge without explicit review and sanitisation.

### 4. Discord support experience
Complete live text-gateway acceptance, private help reference, troubleshooting entry point, customer-scoped status checks and staff handover. Keep staff discovery read-only unless separately authorised. Any future proactive notifications must be opt-in, private and deduplicated. Voice transport is a later, separately gated feature.

### 5. Predictive monitoring and alerts
Build on the existing in-container watchdog, customer-consented monitoring and private inbox alerts. Explore trend-based warnings for repeated crashes, sustained resource pressure, storage thresholds and backup failures. Use bounded sampling, sensible hysteresis and alert deduplication; distinguish a warning from a confirmed incident. External host-level uptime and private alerting remain a separate boundary.

### 6. Game server installation assistant
Offer guided selection of game, edition, version and supported server software. Prefer maintained, reviewed installation templates; validate generated configuration and scripts in an isolated test before offering them. If no safe template exists, explain the gap rather than inventing an install procedure. Keep customer-facing language to “Game Panel” / “Cymru Hosting Game Panel” and “game server install script”.

### 7. Business and account assistant
Continue the existing Business Knowledge / WHMCS direction: explain services and invoices, retrieve current catalogue/pricing through least-privilege access, recommend suitable packages based on stated needs, and offer ticket escalation with customer permission. Fail closed when catalogue data is stale or account identity is not verified. Do not expose billing or account data in public Discord channels.

### 8. Voice support
Treat Welsh/English speech recognition, speech output and Discord voice transport as a distinct future module. Listening must only begin after an explicit user action; no always-on listening. Keep text support complete and usable without voice.

## Small, staged starting increments

1. **Troubleshooting foundation:** define a read-only diagnostic report contract that can combine existing health/status signals and approved knowledge. Include source timestamps, freshness, evidence, confidence, missing data and correlation ID. No repair execution in the first slice.
2. **Knowledge feedback loop:** finish candidate FAQ suggestions and trusted-source freshness controls already tracked under issue #339; require admin approval before publication.
3. **Health presentation:** surface existing monitoring and inbox information in a compact customer health summary rather than introducing another polling system.
4. **Discord handover:** finish text support acceptance and provide staff with a concise, sanitised handover of checks already performed.
5. **Trend alerts:** add one bounded, explainable warning (for example sustained resource pressure) using existing monitoring samples before expanding to predictive scoring.
6. **Installer discovery:** inventory supported games and reviewed templates before implementing template selection or script generation.
7. **Business assistant:** validate catalogue freshness and least-privilege WHMCS access in disposable staging before enabling customer-facing recommendations.
8. **Voice:** begin only after text support is accepted and explicit activation, privacy and retention behaviour are specified.

## Existing work to reuse / avoid duplicating

- Knowledge base: issue #339 and the approved, freshness-aware SQLite knowledge implementation already on main.
- Monitoring: issue #65 and existing consent-based scheduling, adaptive checks, watchdog and private in-app alerts. External host-level monitoring remains outstanding.
- Business Knowledge and WHMCS: already part of the project direction and current staging acceptance sequence in Project Status.
- Discord: existing text integration, processing acknowledgements, private DMs and staff-grant work in the open integration track; complete acceptance and reconcile open PRs before adding another overlapping command framework.
- Capability/action safety: use the existing `orinoco.actions.capabilities` registry and typed application-owned execution boundary.

## Acceptance gates

Each increment needs focused automated tests, exact-head CI, customer/tenant isolation tests where applicable, privacy-safe diagnostics and a clear beta label. Live Game Panel, Discord and WHMCS acceptance must be recorded separately from automated test results. Do not claim predictive accuracy, reduced support volume or performance gains without measured beta evidence.
