# Working Method and Handoff

_Last updated: 19 December 2026 — mainline verification and beta preparation_

### Latest handoff update

- Current main: `d2dee047f5ce467130968ec350d9072d0df85257`.
- PR #406 refreshed this handoff and beta policy; its post-merge Python Tests workflow passed.
- PR #395 (durable Discord status subscriptions) has now been merged as `d2dee047f5ce467130968ec350d9072d0df85257`. Its exact-head Python tests and container build passed before merge; post-merge main Tests and Container build are running.
- PR #396 (Ask Orinoco support boundaries) remains open and conflicts with current main; it must be rebuilt while preserving #404's natural-language status matching and the latest server-manager implementation.
- PR #397 (staff grants/read-only discovery) remains open. Retargeting it to main after #395 surfaced a merge conflict in shared database/worker code; it must be reconciled against the merged subscription schema and worker before any merge.
- Beta policy: experimental features should be included in beta builds and carry clear beta/experimental labels in admin settings. They may be enabled deliberately in the isolated beta environment; do not block beta testing by hiding them. Production deployment is a separate later decision.
- Next engineering work: integrate #397's staff-grant schema and worker changes with the merged #395 status-subscription code, then rebuild #396 against the resulting mainline. Run full Python tests, audits, frontend/static checks, container build and startup smoke against the reconciled candidate. Publish a fresh beta only from reviewed main and record version, source SHA, immutable image tag and registry digest.

This file is the durable continuity note. Read it before continuing development.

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
