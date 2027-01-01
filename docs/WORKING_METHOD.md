> **Host Worker mainline integration update (1 January 2027):** branch now includes latest main commit `707c4e689a20c9594f72545bbd7c1521a8cd7b92` as first parent through merge commit `bcbca0366ad0ace48bb062ec86c78752391056ce`. Mainline game-availability review boundary and console transport are retained. Re-run exact-head Python, container, CodeQL/analysis and custom Caddy checks; independent package and Ubuntu install/recovery/rollback checks passed on the pre-integration head. Do not claim live host acceptance until pairing, heartbeat, renewal/revocation, reboot recovery and Panel/Wings verification are completed.

> **Host Worker mainline integration handoff (1 January 2027):** PR #520's 68 changed files have been ported onto current main in `feat/host-worker-mainline-integration`. Mainline-only work was preserved: diagnostic evidence storage is merged with Host Worker migration tables and schema version is now 39; the `backup` alert component and support-knowledge direct-lookup timing UI are retained. The CA custody document was identical on both branches. The two project handoff docs contain both the current mainline and Host Worker status notes. The original PR #520 remains untouched until the integrated branch passes fresh exact-head CI. Verify Python tests, container smoke, CodeQL, dedicated custom Caddy workflow, independent release checks and disposable Ubuntu install/recovery/rollback. Do not claim live Game Panel acceptance or production readiness.

> **Console snapshot transport handoff (31 December 2026):** Console snapshot transport current-main handoff: branch `feat/console-snapshot-transport-current-main` is based on main after PR #532 merge. Ported the exact six-file transport/test/API-audit slice from PR #433 to avoid the old branch's one-commit divergence. Prior source head `261028f629784954d19a2051ffd9992358f1af6c` passed Python tests, CodeQL, container build/smoke and Ubuntu 24.04 install/recovery/rollback. The new branch requires fresh exact-head CI. Do not claim Discord integration or customer-ready collection; explicit per-request consent, active owner approval and private DM flow remain outstanding.

## PR #532 validation handoff — 31 December 2026

- Initial Python CI on head `e4dc320fe077b72770846df740ab5b01f00b7f85`: 2,239 passed, 1 failed.
- Failure was limited to the storage-unavailable test's expected default metrics dictionary, which did not include the three new zero-valued timing fields. Corrected in `e2a6d6f67aebf9bef0d4715c47089f9457158307`.
- Project Status record: `84442add8bf15d0eda99473e8983feb0e3c97292`.
- Fresh exact-head Python/container/CodeQL checks are still pending. Do not mark the PR ready or merge until confirmed.
- Continue parallel issue work while CI runs; do not ask the owner to rerun or repeat tests already recorded.

---

## Current handoff — 31 December 2026

- Active independent issue slice: PR [#532](https://github.com/lcswolf/orinoco-ai/pull/532), current code head before this handoff update `7f58b0642a4963d2f94f2490d44916ad5b602051`; continuity log update is commit `90642560576bc4ce431ba2dd57cb883d1e11bfe2`.
- PR #532 records aggregate exact/lexical direct knowledge lookup duration and exposes its average in Admin. This is local lookup timing only; do not claim end-to-end latency savings.
- Exact-head CI has not yet been observed. Keep PR draft until Python tests, CodeQL and container build/service smoke pass.
- PR #433 and PR #520 remain separate parallel workstreams. Do not restart or duplicate their implementation while working on other issues.
- Next action: inspect exact-head checks for #532, fix any confirmed failures, then continue the next independent issue from the 43-open-issue audit. Keep this file and `PROJECT_STATUS.md` aligned at each handoff.
## Host Worker CI correction — 31 December 2026

- PR #520's previous exact-head container build failed because the main workflow parsed the optional Host Worker Caddy site with stock Caddy, which does not include the required CRL revocation verifier.
- The dedicated `host-worker-caddy.yml` workflow builds the pinned custom Caddy binary and validates the Host Worker site. The main container workflow now leaves that site to the dedicated workflow and continues validating the default Caddy and Nginx/local mTLS configuration.
- Correction commit: `134b584198bdf1d0277b91e0831f59b6fa348849`; Project Status log update: `462b50669abc62ee21a34b60ff0eeca0509d2783`.
- Fresh exact-head CI is pending/unverified. No merge, release, or beta inclusion is authorised by this correction.
- Next: verify the corrected PR #520 head across container, Python, CodeQL, custom Caddy and disposable Ubuntu host tests; preserve all security/recovery gates.

---

# Working Method and Handoff

_Last updated: 28 December 2026 — main code baseline `4626b0bb140d59f1a31de679fdc9726251a0a432`._

## Latest handoff

- Main code baseline: `4626b0bb140d59f1a31de679fdc9726251a0a432` (28 December 2026).
- PR #492 merged as `1f25c03853ccd1c3e302dd43c626928215bd2a16`: runtime/development hash locks refreshed; lock compilation, hash-based install verification and pip-audit passed. Exact-head full Python tests and container build/startup smoke also passed.
- PR #491 merged as `4626b0bb140d59f1a31de679fdc9726251a0a432`: verified game availability discovery wired into web chat and Discord, including Welsh-aware broad queries and stale/missing-catalogue fail-closed behaviour. Exact-head full Python tests, CodeQL and container build/startup smoke passed. Duplicate PR #481 was closed.
- PR #484 is merged: administrator setup-definition linking is audited and atomic; it does not provision customer servers.
- Post-merge main workflows for the combined #492 + #491 baseline are running. Wait for Tests, Container build and dependency-lock verification to complete before treating the current main baseline as fully validated.
- PR #482 was an older status document based on the 25 December baseline. This branch refreshes the project status and working handoff against the 28 December main SHA.
- Host Worker PRs #472, #485 and #486 remain open and need reconciliation/current-main validation. Keep the worker separate from Orinoco Core; no root credentials in the web process, no arbitrary shell, no remote pairing or fleet verification until the full protocol/security acceptance passes.
- The complete consent-gated diagnostic request/collector/retention workflow remains outstanding under #469/#470. Enhanced evidence collection must remain disabled until owner consent, active staff authorisation, expiry/revocation, bounded redaction and collector-side enforcement are all verified.
- Last published beta baseline recorded: `0.1.0-beta.48` from `c29a9c9d720325506566e71db2af0726d9e58172`. No beta.49 publication, registry digest or live deployment is claimed yet.
- GitHub Actions permission to create PRs has now been enabled by the repository owner; dependency-lock PR automation successfully opened and completed PR #492. No further user setting change is currently requested.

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

1. Reconcile #396 and #397 with current main in a Git-capable workspace; run focused and full tests on each exact rebuilt head.
2. Complete #339's remaining candidate-question workflow and trusted-source refresh/freshness gaps without duplicating the existing knowledge engine.
3. Resolve #363's required check names and dependency-lock workflow policy, then enable main protection through repository settings.
4. Define the independent watchdog and degraded-health contract for #65 alongside #61.
5. Verify current-main container build/smoke, then publish a fresh beta from reviewed main and record immutable image evidence.

## Product context worth preserving

Orinoco is a self-hosted local-model assistant for Cymru Hosting customers. Welsh and English are first-class. Discord and the web UI are important customer entry points. The Game Panel integration must be customer-scoped and fail closed. The owner prefers panel-first operation and wants progress delivered in working increments, with real beta feedback guiding priorities.
