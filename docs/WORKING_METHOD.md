# Working Method and Handoff

_Last updated: 19 December 2026 — verified against main `2288b759800b2810c343ad0fb7c02b959f40843f`_

## Latest handoff

- Current main: `2288b759800b2810c343ad0fb7c02b959f40843f` (PR #408 documentation handoff merge).
- Main Tests run 50554880569 passed on this exact commit: dependency audits, frontend syntax, Python compilation and full tests. Current-main container build/smoke remains unverified.
- PR #400 is merged (merge commit `d2025743617c8efd6f23b9982aa38eea2f4d35df`): quick-effort inference timeout is 150 seconds with the 192-token output cap unchanged. This does not make inference faster; retest on beta.
- PR #396: 2 ahead / 13 behind main; merge base `ce95fea49b0ae04d970d77c3ade3cc9baf76a1aa`. Requires server-manager semantic reconciliation and exact-head CI.
- PR #397: 10 ahead / 13 behind main; same merge base. Requires careful database migration, admin API, hosting API, Discord worker and UI reconciliation plus exact-head CI.
- Old PR #396/#397 Tests and Container build successes are not validation of a rebuilt current-main candidate. Do not force-merge either branch.
- Issue #289 is closed as completed; automated regression coverage is in main, while live beta acceptance remains outstanding.
- Issue #339 has an implemented approved knowledge fast path; remaining candidate FAQ suggestions, trusted-source refresh and measured latency evidence are tracked separately.
- Issue #65 has an in-container watchdog/heartbeats; external host-level heartbeat and private alerting remain outstanding, coordinated with #61.
- Issue #363 remains open: main protection/rulesets are absent and cannot be configured through the available GitHub integration.
- Beta policy: experimental features must be BETA/Experimental-labelled and available for deliberate testing in isolated beta; production rollout remains separate.
- No current-main container build, new beta publication, live staging acceptance, independent security review or production readiness is claimed.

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
