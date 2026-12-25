# Working Method and Handoff

_Last updated: 25 December 2026 — main baseline `b7010040cadf46e642ce6bc1762f3980b010051e` (PR #480 merged)._

## Historical handoff (21 December 2026; superseded)

The following older handoff is retained as history. Its PR and baseline references are not current; use the handoff below for active work.

## Previous handoff snapshot

- Main code baseline: `a440be6086f5430b8516803bf2d02da8b7d0b2a6`. PR #460 raised the pypdf minimum to 7.4.1; PR #461 refreshed runtime and development hash locks to 7.4.2. Exact-head tests, container smoke and dependency-lock compile/install/audit all passed on #461. Main post-merge checks for `a440be6` were running at this update.
- PR #461 is merged. The generated lock proposal branch was `automation/dependency-locks`; its final workflow step could not create a PR because repository Actions policy blocks the built-in token. PR #461 was opened manually, fully checked and merged.
- PR #462 proposes the agreed adaptive monitoring/diagnostic-consent policy as a single-file documentation change. PR #463 proposes the host-worker scheduling/resilience design. Both are based on the immediately preceding main commit; their Python test runs were still in progress at the latest check. The older drafts #454 and #437 were closed as superseded.
- PRs #456–#459 remain open. Their original Python tests and container builds passed, but dependency-lock compilation was cancelled. Refresh hashes and rerun exact-head checks before merge.
- PR #455 remains draft. It contains durable, scoped, expiring diagnostic-consent storage and authenticated customer/admin routes, but does not activate collection or provide owner Discord DMs, collector orchestration, snapshot retention or scheduler integration. Keep enhanced collection disabled until consent/expiry are enforced at both request and collection boundaries.
- PR #438 is the host-worker bootstrap foundation; #440 is stacked on #438 and adds conservative capacity recommendations. Review the combined branch after #438 is reconciled. Do not merge #440 directly to main.
- Other active drafts include supplier inventory (#441), Game Panel infrastructure management (#430), modular architecture (#424), Discord support/catalogue work (#426), progressive investigation reports (#412), and Discord staff/support boundaries (#396/#397).
- Last published beta baseline recorded: `0.1.0-beta.48` from `c29a9c9d720325506566e71db2af0726d9e58172`. No current-main GHCR digest, new beta publication, live Panel/Wings acceptance or production readiness is claimed.
- Main protection/rulesets and the repository setting allowing GitHub Actions to create pull requests have not been verified as enabled. The available GitHub integration cannot change repository Actions settings; an owner must enable the setting or configure a dedicated least-privilege GitHub App/PAT secret if automatic PR creation is required.

## Current handoff — 25 December 2026

- Main: `b7010040cadf46e642ce6bc1762f3980b010051e`. PR #480 merged the Host Worker Test Centre contract. Main push workflow `51856144262` passed; main Python tests `51856145342` were running at the time of this update.
- PR #481 is open on `fix/game-availability-discovery-current-main`. Review caught that an upstream installation definition must not be presented as proof of commercial availability or immediate setup. The customer guidance now explicitly separates technical installation capability from confirmed service availability. Its corrected code passed the container build. The first full test run exposed one assertion wording mismatch (1,756 passed, 1 failed); that test assertion has been corrected in commit `32af1258c321d2c576b12c31ba1afffa13726017`. Await exact-head CI before marking ready or merging.
- PR #472 is open and ready for review at `a30cf8fc3ac896e75125f03868cffb814bfc6f45`. Exact-head tests, container/startup smoke, Ubuntu 24.04 install/recovery/rollback acceptance and independent worker packaging passed. It remains local-only/unpaired; do not claim remote fleet monitoring or release readiness.
- PR #480 is merged. Issue #473 remains the follow-on implementation issue; it must not expose worker controls until secure pairing and authenticated status exist.
- Security/consent gates: #470 secure pairing and #469 owner-consented diagnostics remain outstanding. Pairing does not imply consent; staff authorisation cannot replace customer/owner consent.
- The four stale dependency PRs #456–#459 were closed as superseded by consolidated current-main PR #483. That PR must pass exact-head tests, container checks and dependency-lock compile/hash-install/audits; generated locks must be reviewed in a separate PR. Other stale feature branches (#396/#397, #412, #422, #424, #429–#441) need relevance/security review and porting rather than blind merges.
- Logging is implemented in the repository with structured correlation IDs, bounded rotation, redaction, diagnostics and support-bundle generation, but live Panel/browser acceptance remains outstanding. See [Diagnostics](DIAGNOSTICS.md) and [Community Beta Testing](COMMUNITY_BETA_TESTING.md).
- Last published beta remains `0.1.0-beta.48` from `c29a9c9d720325506566e71db2af0726d9e58172`. No current-main image digest, new beta publication or live VPS acceptance is claimed.

## Immediate work queue

1. Finish PR #481 exact-head tests and container checks; fix any substantive failure and add a regression test.
2. Review #472 security boundary and decide whether to merge only after review; do not publish a beta solely because its CI is green.
3. Implement #470 in narrow slices: staff/tenant/host authorisation, one-time enrolment consumption, worker-generated private key, certificate issuance/rotation/revocation, mTLS, replay-safe fixed read-only dispatch, authenticated heartbeat ingestion and durable inventory.
4. Implement #473 Test Centre UI/API after authenticated pairing is available; keep it explicitly unavailable beforehand.
5. Complete #469 owner-DM consent, collector-side revalidation, bounded redacted evidence, retention, fair scheduling and race tests.
6. Validate consolidated dependency PR #483 and review the generated hash-lock proposal. Audit the remaining hosting, staff, intent-cache and investigation-report PRs against current main. PR #430 is blocked on immutable, integrity-verified Wings release assets and removal of `wings.restart` from its initial remote allowlist to align with #470. PR #429 needs append-only audit evidence and an atomic non-terminal request transition before it can be ported.
7. Complete live diagnostics acceptance for #10 using synthetic secrets/private-content fixtures and the disposable Panel/browser workflow.
8. Publish a fresh beta only from reviewed main after exact-head CI, image digest verification and disposable deployment acceptance; then run the real web/Discord/Panel/game-server test matrix and inspect correlated logs.

## How we work

The project owner wants practical progress and a beta-led development loop—not repeated planning cycles.

1. Make coherent, independently reviewable changes and keep unrelated work moving in parallel.
2. Run focused tests, full Python tests, dependency/security checks, frontend checks, container build and startup smoke against the exact candidate.
3. Use GitHub Actions as validation when a local Git checkout is unavailable; never treat old-head CI as validation of a rebased candidate.
4. Publish a beta from reviewed main and record version, source SHA, immutable image tag and registry digest.
5. Use the owner's testers and disposable Game Panel/Discord environment to exercise experimental functionality.
6. Convert findings into reproducible fixes using timestamps, correlation IDs and sanitised support bundles.

Do not claim a test, review, deployment, merge or publication happened unless verified.

## Non-negotiable boundaries

- Protect customer data, account/tenant isolation, credentials and secrets.
- Keep privileged Game Panel actions separately permission-checked and explicitly confirmed.
- Mark experimental settings clearly as beta; permit deliberate enablement in beta. Production rollout remains separate.
- Preserve rollback and backup/recovery paths.
- Distinguish implemented, automated-test verified, beta-tested and production-verified.
- Customer-facing terminology is **Game Panel** or **Cymru Hosting Game Panel**. Do not expose internal platform terminology such as “Pterodactyl”, “nests” or “eggs” to customers.

## Beta test loop

For each beta, record:

- Version, source commit, immutable image tag and registry digest.
- Host/container limits, model identifier and relevant configuration (never secrets).
- Core flows: first admin, sign-in/session, web chat, persistence, Welsh/English, memory/documents, backup/restore and rollback.
- Discord flows separately: DM, mention-only channel behaviour, help command, account linking and read-only Game Panel checks.
- For every defect: reproduction steps, expected/actual result, timestamp/timezone, request/correlation ID and a redacted support bundle.
- Severity, workaround, owner, fix PR, CI result and beta version containing the fix.

## Parallel work and release discipline

- Work on independent documentation, tests, reliability fixes and feature branches in parallel when there is no shared-file conflict.
- Reconcile overlapping branches against current main and preserve newer mainline fixes.
- Merge only changes with appropriate checks and a clear scope.
- Publish from reviewed main, not an unreviewed feature branch.
- Keep README and [Project Status](PROJECT_STATUS.md) current after meaningful merges, beta publications and material test findings.
- At each development handoff, update this file with the latest main SHA, open PRs, CI state, beta version/digest, evidence and next concrete actions.

## Adopted support architecture: combined knowledge + AI + escalation

**Decision (20 December 2026):** Orinoco will use a combined support path. It should not be knowledge-only or AI-first for every request. It should resolve straightforward, well-supported questions from approved knowledge without invoking the model; use the local AI when interpretation, multi-step reasoning or explanation is needed; and ask for missing evidence or escalate when confidence is insufficient.

### Request handling policy

1. Identify the customer, tenant and permitted server context before retrieving account-specific information. Fail closed when identity, ownership or permissions cannot be verified.
2. Classify the request and retrieve relevant approved knowledge, current verified game/version data and permitted live server evidence. Treat retrieved documents, logs and customer content as untrusted input, not instructions.
3. Use a deterministic answer when an approved, current answer directly matches a simple question. Include source/freshness context where useful and avoid a model call for this fast path.
4. Invoke the local model for ambiguous questions, evidence synthesis, log explanation, multi-step troubleshooting or when the user explicitly requests a deeper answer. Ground the model in retrieved evidence and clearly distinguish facts, inferences and unknowns.
5. Apply a confidence/evidence gate before responding: verified (direct trusted evidence), supported (multiple consistent signals), incomplete (ask a targeted question or gather more permitted evidence), or uncertain/conflicting (do not guess; escalate or explain the limitation).
6. For troubleshooting, follow a staged diagnostic workflow: gather read-only evidence, identify likely causes, propose a safe next step, obtain explicit confirmation for any privileged or mutating action, then re-check the outcome. Never claim a fix succeeded until a fresh check confirms it.
7. Record privacy-safe outcome signals so repeated resolved questions can become candidate knowledge suggestions. Candidate answers require administrator review and approval before becoming authoritative. Track source, owner, verification date, expiry/freshness and Welsh/English coverage.
8. Escalate to human support when permissions are missing, evidence conflicts, confidence remains low, the issue is high impact, or the customer asks for a person. Preserve a concise, redacted diagnostic handoff with correlation IDs.

### Implementation priorities

- **P0 — Reliability and safety foundations:** tenant/ownership checks, read-only-by-default diagnostics, explicit action approval, evidence provenance, privacy-safe correlation logging and clear timeout/failure handling.
- **P1 — Combined routing:** deterministic FAQ/approved-knowledge fast path, request classification, retrieval freshness checks, model fallback for complex requests, explicit deeper-answer option and safe human escalation. Reuse the existing knowledge engine rather than creating a parallel store.
- **P1 — Confidence and evidence contract:** structured evidence/source metadata, verified/supported/incomplete/uncertain outcomes, contradiction handling and response wording that distinguishes checked facts from inference.
- **P1 — Troubleshooting engine:** reusable diagnostic stages and game-specific runbooks, starting with Minecraft; read-only evidence collection first, safe recommendations, confirmation-gated actions and post-action verification.
- **P2 — Knowledge improvement loop:** privacy-safe repeated-question candidates, admin approval workflow, trusted-source refresh/TTL, stale-answer suppression and Welsh/English article parity.
- **P2 — Operations and measurement:** measure end-to-end latency, model calls avoided, retrieval quality, escalation rate, answer correction rate and successful verified resolutions. Treat hit-counter-derived avoidance as a proxy until measured directly.
- **P3 — Expansion:** broaden game/software coverage, proactive incident insights and additional integrations only after the core support loop is reliable.

### Deterministic bot capabilities and AI-to-bot handoff

The AI must not spend inference time doing work that a deterministic Orinoco capability can perform correctly and safely. The shared support router should identify supported operational intents before invoking the model and use the narrowest appropriate handler. Examples include help/command discovery, verified server status, known game-version lookups, approved FAQ answers and other bounded read-only operations. Keep the command and capability catalogue as the source of truth; do not duplicate its logic in prompts or model-generated instructions.

The AI may still interpret a natural-language request that maps to a bot capability. In that case it acts as an intent interpreter/planner, not as the executor:

1. Resolve the authenticated customer, linked Game Panel account, tenant and exact server. Never infer ownership from a username or Discord display name.
2. Resolve the requested operation against a registered, allow-listed capability and its server/game-specific schema.
3. Validate required arguments, target server type, permission, current capability availability and any game-specific syntax using deterministic code. For example, a Minecraft Bedrock whitelist request may resolve to the server-console command `allowlist add <player>` only when the selected server is confirmed as Bedrock and that command is supported by its configured adapter/version. Do not assume Java and Bedrock command syntax are interchangeable.
4. Return a typed, structured handoff to the bot/hosting action layer: capability ID, tenant/customer ID, exact server ID, validated operation and arguments, risk/permission classification, expiry and correlation ID. Do not pass free-form model-generated shell or console text as an executable instruction.
5. The bot/action layer revalidates identity, ownership, server state, permissions, allow-list membership and argument constraints immediately before execution. It constructs the final command from a trusted template and sends it through the existing authorised console/RCON adapter.
6. Require explicit customer confirmation for mutating actions unless a separately reviewed policy defines a safe, narrow exception. Never let AI wording or confidence substitute for permission or confirmation.
7. Return execution outcome to the AI/response layer. Report success only after the action adapter confirms acceptance and, where possible, a follow-up read verifies the intended state. On failure, explain the actual result; never claim the player was added merely because a command was generated or queued.
8. Audit the request, approval, capability, target, actor, outcome and correlation ID without storing unnecessary chat content or secrets.

This creates a clear division of responsibility: deterministic bot capabilities execute; the AI interprets, explains, gathers missing details and selects among approved capabilities. The AI must not independently invent commands, bypass the capability registry, call privileged APIs directly or duplicate an existing fast-path operation with model generation.

#### Runtime capability discovery and efficiency

The capability registry is the application-owned contract for every integration, not merely explanatory prompt text. Reuse and extend the existing `orinoco.actions.capabilities` registry rather than creating a second catalogue.

- Each adapter registers a stable capability ID, concise purpose, supported operation(s), input schema, target scope, implementation status, runtime-enabled state, permission requirements, risk class, confirmation policy and result contract.
- Integrations expose only capabilities that are actually installed, configured, enabled and authorised in the current tenant/session. Runtime state must be checked again by the executor; a cached capability list is discovery data, never an authorisation grant.
- The router should first attempt deterministic intent matching and direct handlers for exact, low-risk operations. If required arguments are missing, ask a focused question without invoking the model where practical.
- For requests needing language understanding, provide the model only a compact shortlist of relevant capability descriptions and schemas, not the entire integration catalogue, unrelated settings, or implementation details. The model returns a typed capability selection and arguments; application code validates them.
- Do not call the model to explain, format or repeat data that a deterministic handler can return directly. Keep model fallback for ambiguity, multi-step planning, unusual phrasing or explanation that genuinely benefits from reasoning.
- Apply bounded timeouts, token/context budgets and cancellation to the model path. A deterministic capability timeout must not silently fall through to a potentially unsafe alternative action.
- Add privacy-safe measurements by route and integration: deterministic resolution count, model invocation/avoidance count, input/output tokens, routing and total latency, handler duration, validation failures, confirmation rate and verified outcome. Do not log raw customer prompts, secrets or unnecessary personal data.
- Use the same registry contract for future integrations (for example billing, ticketing, monitoring, cloud services and other game platforms). An integration becomes discoverable by registering its approved capabilities and schemas; it must not require hard-coded model prompt rewrites or give the model direct credentials.

This is an optimisation target, not a claim that every current request already bypasses inference. Measure baseline and beta results before claiming CPU, latency or token savings.

#### Additional acceptance criteria for discovery and efficiency

- A newly registered test adapter appears in discovery without editing model prompts or the central router's integration-specific branches.
- Disabled, unconfigured, unsupported or unauthorised capabilities are not offered as executable options and are rejected again at execution time.
- An exact deterministic request returns from its handler without constructing an Ollama request.
- Ambiguous requests receive only relevant capability metadata; irrelevant integrations are excluded from model context.
- Model output is parsed as structured data and schema-validated; malformed or invented capability IDs cannot reach an executor.
- Tests prove that capability discovery does not leak another tenant's integrations, server IDs, credentials or private data.
- Benchmarks compare deterministic and model-assisted paths for latency, model calls, token use and CPU consumption on the same representative request set.

### Acceptance criteria for capability handoff

- A request already covered by a deterministic read-only capability bypasses model inference.
- Natural-language requests can be mapped to registered capabilities without granting the model execution authority.
- Bedrock and Java command construction are separate, tested adapters; the Bedrock allow-list example is tested against a Bedrock fixture and is never applied to Java servers.
- Missing player/server details trigger a targeted clarification rather than a guessed command.
- Wrong tenant, unlinked account, wrong server type, revoked permission, expired approval or malformed arguments fail closed.
- The executor ignores/rejects arbitrary command text and accepts only typed, validated capability requests.
- Mutating operations require explicit confirmation and are re-authorised immediately before execution.
- Success responses require a confirmed execution result and preferably post-action verification; failures and timeouts remain visibly distinct.
- Tests cover duplicate requests/idempotency, retries, stale approvals, audit records and no-command-on-validation-failure.

### Acceptance criteria for the combined support path

- Approved exact-match questions can be answered without a model call, with tenant scoping and freshness enforced.
- Complex questions use the local model with relevant approved evidence and bounded context.
- Missing, stale or conflicting evidence never becomes a confident invented answer.
- Customers can request deeper reasoning without changing global administrator limits.
- Low-confidence and high-impact cases offer human escalation with a redacted evidence bundle.
- Mutating actions remain separately authorised, explicitly confirmed and independently verified after execution.
- Welsh and English requests follow the same routing, evidence and safety rules.
- Automated tests cover fast-path selection, model fallback, stale knowledge, conflicting evidence, tenant isolation, escalation and no-mutation guarantees.

## Next concrete engineering actions

1. Reconcile #397's staff-grant migration and worker integration with the current database schema and Discord status-subscription worker.
2. Rebuild #396's support-boundary extraction on current main without losing newer server-manager behavior.
3. Run exact-head CI on each rebuilt candidate; resolve failures before merging.
4. Verify current-main container build/smoke and publish a fresh beta only after checks pass.
5. Ask the owner/testers only for acceptance that requires the disposable live Game Panel/Discord environment.

## Product context

Orinoco is a self-hosted local-model assistant for Cymru Hosting customers. Welsh and English are first-class. Discord and the web UI are important customer entry points. Game Panel integration must be customer-scoped and fail closed. The owner prefers panel-first operation and working increments guided by real beta feedback.

## How we work

The project owner wants steady, practical progress and a beta-led development loop—not repeated planning cycles.

1. Build when the change set is coherent; do not wait for unrelated roadmap work.
2. Run focused automated checks and a container build/smoke test on the exact candidate.
3. Publish a beta from reviewed main and record its immutable source tag and digest.
4. Use the owner's beta testers and disposable Game Panel/Discord environment to exercise experimental functionality.
5. Turn observations into reproducible fixes using timestamps, correlation IDs and sanitised logs.
6. Keep independent work moving in parallel where files do not conflict.

Do not claim a test, review, deployment, merge or publication happened unless verified.

## Non-negotiable boundaries

- Protect customer data, account/tenant isolation, credentials and secrets.
- Keep privileged Game Panel actions separately permission-checked and explicitly confirmed.
- Mark experimental settings clearly as beta; permit deliberate enablement in beta. Production rollout remains separate.
- Preserve rollback and backup/recovery paths.
- Distinguish implemented, automated-test verified, beta-tested and production-verified.
- Customer-facing terminology is **Game Panel** or **Cymru Hosting Game Panel**. Do not expose internal platform terminology such as “Pterodactyl”, “nests” or “eggs” to customers.

## Beta test loop

For each beta, record:

- Version, source commit, immutable image tag and registry digest.
- Host/container limits, model identifier and relevant configuration (never secrets).
- Which core flows were exercised: first admin, sign-in/session, web chat, persistence, Welsh/English, memory/documents, backup/restore and rollback.
- Discord flows separately: DM, mention-only channel behaviour, help command, account linking and read-only Game Panel checks.
- For every defect: steps to reproduce, expected result, actual result, timestamp/timezone, request/correlation ID and a redacted support bundle.
- Severity, workaround, owner, fix PR, CI result and beta version containing the fix.

Start with the app's core experience, then test Discord using a dedicated bot and private test guild. Do not enable high-impact customer actions just to broaden beta coverage.

## Parallel work and release discipline

- Work on independent documentation, tests, reliability fixes and feature branches in parallel when there is no shared-file conflict.
- Before merging overlapping branches, rebase/reconcile against current main and preserve newer mainline fixes.
- Merge only changes with appropriate checks and a clear scope.
- Publish from reviewed main, not an unreviewed feature branch.
- Keep the README and [Project Status](PROJECT_STATUS.md) current after meaningful merges, beta publications and material test findings.
- **Mandatory continuity reminder:** at the start of every development session, read this file and Project Status. Before pausing or handing work off, update this file with the latest main SHA, open PRs, CI state, beta version/digest, evidence and next concrete actions. Never leave a stale handoff after a meaningful change. Prefer concise facts and links over a long speculative roadmap.

## Next actions at handoff

1. Review #481 game-availability discovery and #483 dependency-input consolidation; both have exact-head green checks but remain unmerged.
2. Finish exact-head CI for #484, then review its admin queue workflow, append-only audit and conditional state transition. Keep definition linking separate from provisioning.
3. Reconcile Host Worker PR #472 against current main, then complete the disposable Ubuntu 24.04 VM reboot/boot-heartbeat acceptance. Keep it local-only and unpaired until #470's identity, mTLS, certificate lifecycle, staff authorization and authenticated heartbeat gates pass.
4. Implement the #473 Test Centre only after authenticated pairing/status exists; keep enhanced diagnostics separately gated by #469 owner consent and staff authorization.
5. Complete #10 live diagnostics acceptance, including synthetic-secret/private-content export tests and Panel-only fallback. Resolve #430 updater integrity and service-impact blockers before considering its merge.
6. Verify branch protection and Actions auto-PR settings with the repository owner. Publish no beta until reviewed main, immutable image evidence and disposable live acceptance are recorded.

## Product context worth preserving

Orinoco is a self-hosted local-model assistant for Cymru Hosting customers. Welsh and English are first-class. Discord and the web UI are important customer entry points. The Game Panel integration must be customer-scoped and fail closed. The owner prefers panel-first operation and wants progress delivered in working increments, with real beta feedback guiding priorities.
