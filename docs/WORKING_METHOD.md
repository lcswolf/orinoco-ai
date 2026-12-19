# Working Method and Handoff

_Last updated: 19 December 2026 — verified against main `87bc60676e43fba454735ce2d57c254050daa235`_

## Latest handoff

- Current main: `87bc60676e43fba454735ce2d57c254050daa235` (merge commit for PR #407, handoff documentation reconciliation).
- Main push-triggered Tests workflow run 50553546685 completed successfully. A current-main container build/smoke result has not been verified for this commit.
- PR #395 (durable Discord status subscriptions) is merged. PR #396 (Ask Orinoco support boundaries) and #397 (Discord staff grants/read-only discovery) remain open and require proper Git reconciliation and exact-head CI; their earlier green checks are stale.
- PR #396 has 2 commits ahead and 12 behind main; PR #397 has 10 commits ahead and 12 behind main. Preserve newer mainline changes; do not merge either stale head.
- Issue #289 (Discord Ask Orinoco status/support failure) is closed as completed after verifying fresh-status short-circuit, account/server revalidation, correlation-linked stage logging, duplicate-response protection and regression tests in main. Live beta acceptance remains separate.
- Issue #339 has substantial implementation in main: bounded local SQLite knowledge, Welsh-aware retrieval, exact/conservative lexical matching, approved-only context, expiry/verification, admin curation and aggregate metrics. Remaining work includes candidate FAQ suggestions from resolved support requests and a more complete trusted-source refresh workflow.
- Issue #363 remains open: main is unprotected and repository rulesets are empty. The connected GitHub actions do not expose a branch-protection write operation; exact required check names and the dependency-lock direct-push workflow must be reconciled before protection is enabled.
- Issue #65 remains open for independent external watchdog/heartbeat and unified degraded-health reporting; coordinate with scheduler/incident work #61.
- Beta policy: experimental features belong in beta builds and must be clearly labelled BETA/Experimental. Do not claim a new beta until the manual publish workflow, immutable source-SHA tag and registry digest are verified.
- No live Game Panel/Discord acceptance, independent security review, new beta publication or production readiness is claimed.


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
