# Working Method and Handoff

_Last updated: 19 December 2026 — mainline verification and beta preparation_

### Latest handoff update

- Current main: `ae40bb62900a4dd999bc364d56f33f6c9740fa26`.
- PRs #404 and #405 are merged.
- Mainline Python Tests passed on this commit: **1,630 passed**. The post-merge push run currently reports only the Tests workflow; a matching container build has not yet been verified.
- Beta publish run #49 succeeded, but was built from older source `a1e112cb40eff1177ebdeaad2dcba62e8a55e1a1`; it does not include #404/#405 and is not the beta to hand to testers for the latest work.
- PR #395 (Discord status subscriptions), #396 (Ask Orinoco support boundaries), and #397 (Discord staff grants/read-only discovery) remain open and are based on `ce95fea49b0ae04d970d77c3ade3cc9baf76a1aa`. Compared with current main they are diverged: #395 is 1 ahead/7 behind, #396 2 ahead/7 behind, #397 10 ahead/7 behind. #396 has merge conflicts; #395 and #397 overlap in `orinoco/db.py` and `orinoco/discord/worker.py`.
- Beta policy: experimental features should be included in beta builds and carry clear beta/experimental labels in admin settings. They may be enabled deliberately in the isolated beta environment; do not block beta testing by hiding them. Production deployment is a separate later decision.
- Next engineering work: reconcile shared database/worker changes across #395/#397 and rebase #396 while preserving #404/#405 and newer mainline fixes. Run full Python tests, audits, frontend/static checks, container build and startup smoke against the reconciled candidate. Then publish a fresh beta from reviewed main and record version, source SHA, immutable image tag and registry digest.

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
