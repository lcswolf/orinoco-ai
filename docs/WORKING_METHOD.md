# Working Method and Handoff

_Last updated: 19 December 2026 — after PR #404 merge_

### Latest handoff update

- Latest main commit: `cbea5bb98b3f52259fb9e4cc8e401febade483d1` (PR #404 merged).
- PR #404 natural-language server-status intent matching is merged; its Tests and Container build workflows passed on head `e1ef1174c6e1ca1e3ee4aa2bf806332a0031d86a`.
- Beta publication run #49 is in progress from source commit `a1e112cb40eff1177ebdeaad2dcba62e8a55e1a1`; do not treat it as published until the run succeeds and its image digest is verified. The image will not include PR #404 because that merge occurred after the workflow was dispatched.
- Open PRs #395–#397 remain unmerged. Their prior Python Tests and Container build runs passed on their recorded heads, but they are based on older main and require reconciliation. #395 and #397 overlap in database/worker code; #396 overlaps newer Ask Orinoco changes. Do not merge until rebased/reconciled and their disposable live acceptance gates pass.
- Next: verify beta #49; rebase/rebuild each safe PR independently on current main; preserve newer mainline fixes; update this handoff after each meaningful merge or release.

This file is the durable continuity note for anyone (including a future ChatGPT session) continuing Orinoco development. Read it before proposing a new plan or asking the project owner to repeat decisions.

## How we work

The project owner wants steady, practical progress and a beta-led development loop—not repeated planning cycles.

1. **Build when the change set is coherent.** Do not wait for every roadmap feature or theoretical acceptance exercise to be complete.
2. **Run focused automated checks.** Tests, dependency/security audits, static checks and container build/smoke tests should pass for the relevant source commit.
3. **Publish a beta from reviewed main.** Record the exact source commit, immutable image tag and registry digest. A PR build is not a published beta.
4. **Test with real people and realistic workflows.** The owner has a group of willing testers. Use their feedback and actual support bundles as evidence.
5. **Turn observations into reproducible fixes.** Record expected versus actual behaviour, timestamps, correlation/request IDs, relevant redacted logs and environment details.
6. **Repeat quickly.** Merge safe fixes, publish the next beta when focused checks pass, and keep other independent work moving in parallel where practical.

Do not run in circles, repeatedly re-plan settled decisions, or hold ordinary improvements behind unrelated unfinished features. Do not claim a test, review, deployment, merge or publication happened unless it is verified.

## Non-negotiable boundaries

- Protect customer data, account/tenant isolation, credentials and secrets.
- Keep privileged Game Panel actions separately permission-checked and explicitly confirmed.
- Keep optional staff grants, recurring status subscriptions and customer power actions disabled until their own disposable live acceptance is complete.
- Preserve rollback and backup/recovery paths.
- Be honest about the difference between implemented, automated-test verified, beta-tested and production-verified.
- Customer-facing terminology is **Game Panel** or **Cymru Hosting Game Panel**. Do not expose internal platform terminology such as “Pterodactyl”, “nests” or “eggs” to customers.

## Current handoff — 19 December 2026

### Published beta

- Version: `0.1.0-beta.48`
- Source commit: `c29a9c9d720325506566e71db2af0726d9e58172`
- Mutable beta tag: `ghcr.io/lcswolf/orinoco-ai:latest-beta`
- Immutable tag: `ghcr.io/lcswolf/orinoco-ai:sha-c29a9c9d720325506566e71db2af0726d9e58172`
- Registry digest recorded at publish: `sha256:d5fc13d05d650bedb39bfa5c18d8cc1313ae653e26c3462d001b3e3937d5da2d`
- Publishing workflow: [run 50516886091](https://github.com/lcswolf/orinoco-ai/actions/runs/50516886091)

### Real beta issue and active fix

The owner supplied a support bundle and screenshots from a running beta instance:

- Discord acknowledged the user's message, then returned a generic failure.
- The bundle records `llm.request_failed`, `error_code=timeout`, `failure_stage=transport`, model `qwen3:4b-instruct`; Discord's processing failure carries the same timeout.
- Web chat returned HTTP 500 after approximately 90 seconds.
- The bundle's 20 recorded samples average approximately 94.5 seconds per reply and 7.12 tokens/second.
- The host dashboard screenshot showed 4 CPU cores available, 6 GiB memory allocated and about 3.22 GiB in use at capture time.

**PR #400** ([quick inference timeout fix](https://github.com/lcswolf/orinoco-ai/pull/400)) raises the quick-effort timeout from 90 to 150 seconds, retaining the 192-token output cap. PR #400 is merged as `d2025743617c8efd6f23b9982aa38eea2f4d35df`. Its Python Tests and Container build workflows passed on the PR head; post-merge main workflows are running.

Important follow-up: the console screenshot's `[GIN] ... 500 ... POST /api/chat` line is from Ollama's local API service, not evidence by itself that Orinoco's FastAPI route returned 500. The Ollama client maps an upstream HTTP status error to `OllamaError`, and the chat route maps `OllamaError` to HTTP 503; an existing API test asserts that mapping. The supplied bundle has no matching web request traceback/event, so the browser-facing status still needs direct verification. In the next test, correlate the browser request with Orinoco app logs and Ollama logs. Do not assume the timeout increase alone fixes the entire failure path. Also monitor whether 150 seconds merely hides slow inference; improve actual latency separately if evidence supports it.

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
