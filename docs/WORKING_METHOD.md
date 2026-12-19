# Working Method and Handoff

_Last updated: 19 December 2026 — verified against main `7c5d27f20b37006faf606d4e0766774ebfae7f77`_

## Latest handoff

- Current main: `7c5d27f20b37006faf606d4e0766774ebfae7f77` (commit message: docs: refresh project status after Discord subscriptions merge).
- Main-branch Tests workflow run 50552434010 completed successfully. This confirms the Python test workflow only; it does not establish a current container build, beta publication or live acceptance.
- PR #396 (Ask Orinoco support boundaries) is open at `5e1674b05b8a03386773464a99a1e51de13877e8`. It is 2 commits ahead and 11 behind main, with merge base `ce95fea49b0ae04d970d77c3ade3cc9baf76a1aa`. Its previous CI success is for that old head, not a rebuilt mainline candidate.
- PR #397 (Discord staff grants/read-only discovery) is open at `6e60090687dd9233e435e0de93c1a44e13354e7a`. It is 10 commits ahead and 11 behind main, with the same old merge base. Its previous CI success is also for the old head.
- Both PRs overlap mainline history. #396 modifies the server manager and adds injectable support boundaries. #397 modifies database, admin routes, hosting API, Discord worker, UI and tests. Do not replace current shared files with old branch versions.
- Beta policy: experimental features belong in beta builds and must be clearly labelled BETA/Experimental in admin settings. Keep controls available for deliberate testing in the isolated beta environment. Production rollout is a separate decision.
- The beta publishing workflow is manually triggered. Do not claim a new beta exists until the workflow, immutable source-SHA image tag and registry digest are verified.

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

1. Confirm post-merge main Tests and Container build for #400 merge commit `d2025743617c8efd6f23b9982aa38eea2f4d35df`.
2. Investigate web chat HTTP 500 versus the route's tested 503 mapping; capture a correlation-linked request failure to identify the actual layer.
3. Publish the next beta from updated main after checks pass; record immutable tag and digest.
4. Have the owner/testers repeat the same short web chat and Discord prompts, then compare timings and failure logs with beta 0.1.0-beta.48.
5. Keep the independent #395–#397 tracks moving, but do not make them prerequisites for learning from the core beta.

## Product context worth preserving

Orinoco is a self-hosted local-model assistant for Cymru Hosting customers. Welsh and English are first-class. Discord and the web UI are important customer entry points. The Game Panel integration must be customer-scoped and fail closed. The owner prefers panel-first operation and wants progress delivered in working increments, with real beta feedback guiding priorities.
