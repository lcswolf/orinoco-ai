# Post-merge repository audit

## Latest follow-up (21 December 2026, later update)

- PR #460 merged: pypdf declared minimum raised to 7.4.1.
- PR #461 merged: generated runtime and development hash locks now pin pypdf 7.4.2; the optional Discord lock was unchanged. Exact-head Python tests, container build/startup smoke, dependency-lock compilation, hash-based installation and runtime/development/Discord pip-audit checks all passed.
- PR #461 merge commit: `a440be6086f5430b8516803bf2d02da8b7d0b2a6`. Main post-merge Tests, Container build and dependency-lock workflows were running at the time of this note.
- The dependency-lock automation successfully regenerated, installed and audited the lock files, then pushed `automation/dependency-locks`. GitHub blocked the Actions token from creating the pull request. PR #461 was opened manually, reviewed and merged. Owner action is required to enable the repository setting “Allow GitHub Actions to create and approve pull requests” or configure a dedicated least-privilege app/token if fully automatic PR creation is desired.
- PR #462 proposes the adaptive monitoring and diagnostic-consent policy contract. PR #463 proposes host-worker scheduling/resilience. Both are documentation-only PRs with Python tests running at the latest check; the earlier drafts #454 and #437 were closed as superseded.
- PR #455 remains a draft consent-storage/API foundation, not an active diagnostic collector. Owner Discord DMs, collector orchestration, snapshot retention and scheduler enforcement remain outstanding.
- PRs #456–#459 remain open; original test/container checks passed but lock compilation was cancelled. Rebase and refresh lock files before merge.
- PR #438/#440 remain a stacked host-worker implementation track. No live host installation or disposable Ubuntu acceptance is claimed.
- The last recorded published image remains beta `0.1.0-beta.48`; no current-main GHCR digest or new beta publication is verified. No live Panel/Wings or Discord gateway acceptance, independent security review, new beta deployment or production readiness is claimed.

---


## Latest follow-up (21 December 2026)

- PR #460 merged: pypdf minimum raised from 7.2.0 to 7.4.1. Tests, container build and dependency-lock verification passed on its PR head.
- Main merge commit: `bb2932b9a838d900cb74df2d5c418b3c2522264b`. Its post-merge Tests, Container build and lock compilation/installation all passed.
- The dependency-lock workflow's final proposal step failed because GitHub Actions is not permitted by repository policy to create pull requests. The workflow successfully compiled and installed the lock files, audited runtime dependencies, and pushed `automation/dependency-locks` at `499fd5eba00fe50a97cce4c69abe44deeac254cc`.
- PR #461 was opened manually from that preserved branch. It updates pypdf to 7.4.2 in `requirements.lock` and `requirements-dev.lock`; the optional Discord lock is unchanged. Exact-head Tests, Container build and lock workflow checks were queued/in progress at this audit update. Review and merge only after all finish successfully.
- PRs #456–#459 remain open. Their original Python test and container jobs passed, but their dependency-lock compilation jobs were cancelled. They require refreshed hashes and exact-head checks before merging.
- Documentation refreshes updated README, Project Status, this audit and the working handoff. The recorded published image baseline is still beta `0.1.0-beta.48`; no current-main image digest or new beta publication is verified.
- PR #455 remains a draft foundation for expiring diagnostic consent; it does not activate data collection. PR #438/#440 remain a stacked host-worker implementation track. Other feature drafts remain subject to integration and live acceptance gates.
- No live Panel/Wings or Discord gateway acceptance, independent security review, new beta deployment or production readiness is claimed.

**Repository policy follow-up:** enable “Allow GitHub Actions to create and approve pull requests” only if the owner wants the existing workflow to open PRs automatically. Otherwise use a dedicated least-privilege GitHub App/PAT secret or retain the documented manual PR step. Do not broaden permissions beyond what is needed.

---


## Latest follow-up (5 December 2026)

PRs #174–#187 have now been merged into main. The latest merged code commit is `ad89172dde9024be19b1c461625ed73d3866aa51`.

- PR #174 sanitises remote Bedrock/RakNet version metadata.
- PR #175 permits public Discord Minecraft status checks without account linking while keeping linked customer hosting support private.
- PR #176 prevents private hosting support and one-off Minecraft status turns from being persisted as chat conversations.
- PR #177 preserves adaptive CPU controller state across short-lived Ollama clients.
- PR #178 makes the watchdog recognise Discord credentials stored through Admin settings.
- PR #179 aligns robots.txt matching with Orinoco's webpage-fetch user-agent.
- PR #180 refreshes dependency minimums, hash locks and the pinned Docker login action.
- PR #181 adds bounded Pterodactyl pagination (up to 2,000 servers) and preserves bounded Retry-After values from HTTP 429 responses.
- PR #182 adds explicit per-server customer monitoring consent, customer opt-out controls, ownership validation and automatic consent revocation on credential replacement/disconnection.
- PR #183 adds the default-off supervised monitoring worker: durable leases, fair customer rotation, deterministic staggering, incident priority with routine capacity reserved, adaptive cadence, provider-wide rate-limit backoff and aggregate scheduler health.
- PR #184 shares one global capacity budget between scheduled monitoring and user-triggered resource refreshes, and applies Panel Retry-After backoff to both.
- PR #185 adds explicit per-server private inbox alert preferences, deduplicated incident/recovery notifications, account-scoped inbox/read routes and customer UI.
- PR #186 corrects the adaptive scheduler's CPU pressure calculation to use effective cgroup/affinity CPUs, adds regression tests, updates the architecture schema reference to v21 and refreshes the Discord/Pterodactyl staging runbooks.
- PR #187 fixes an on-demand refresh capacity bypass when proactive monitoring is disabled and adds a regression test.
- Main Python tests after #187: **886 passed, 6 warnings** ([run 47504921586](https://github.com/lcswolf/orinoco-ai/actions/runs/47504921586)).
- CodeQL Python, JavaScript/TypeScript and Actions: **all passed** ([run 47504921661](https://github.com/lcswolf/orinoco-ai/actions/runs/47504921661)).
- Container build and startup/service smoke test: **passed** ([run 47504921578](https://github.com/lcswolf/orinoco-ai/actions/runs/47504921578)).
- No pull requests are currently open.

Monitoring and inbox alerts remain disabled by default. Alerts are private to the signed-in Orinoco account and require a separate per-server opt-in. Optional Discord DM delivery is not implemented; public Discord questions still do not require account linking. These automated results do not establish live Panel/Wings, Discord gateway, WHMCS or website acceptance. No new beta image was published or deployed. The next safe step remains a separate disposable staging host when the project owner is ready; do not alter the existing game server.

---

**Audit baseline:** `main` at `eb80873820a90a0e71386dde9597a6d498425e4f` (29 November 2026).  
**Scope:** source/documentation consistency after the seven recent merges. This is a repository and CI audit, not a live deployment or independent penetration test.

## Executive summary

Seven pull requests have been merged into `main`:

| PR | Change |
| --- | --- |
| #71 | Welsh reply selection and memory improvements |
| #72 | Administrator dashboard and module status |
| #73 | Secure Pterodactyl Egg cookie setting |
| #74 | Memory reference-context cleanup |
| #75 | Acceptance checklist |
| #76 | Provider-neutral health aggregation contract |
| #77 | Administrator model-performance monitoring |

The final merge of #77 is commit `eb80873820a90a0e71386dde9597a6d498425e4f`.

## Verification at the audit baseline

- Main-branch Python test workflow: **passed** (run [46320304280](https://github.com/lcswolf/orinoco-ai/actions/runs/46320304280)).
- Main-branch dependency/lock workflow: **passed** (run [46320304644](https://github.com/lcswolf/orinoco-ai/actions/runs/46320304644)).
- Main-branch container workflow: **passed** (run [46320304288](https://github.com/lcswolf/orinoco-ai/actions/runs/46320304288)); Compose, shell, Egg JSON and proxy-template validation passed, the image built, and the container startup/service smoke test passed.
- PR #77 Python tests and its container build/startup smoke test: both **passed** on the PR head before merge. The main-branch workflow is still tracked separately above.
- No image was published from this main commit as part of the audit. No server was created or deployed.

## Confirmed implementation details

### Welsh and English

- Automatic reply-language selection and explicit one-turn language requests are implemented in the chat context builder.
- Per-user language preference remains automatic, English or Welsh.
- Automated tests cover Welsh phrasing, English defaults, explicit overrides and English questions that mention Welsh words.
- The selected Ollama model's actual Welsh/English response quality has not yet been benchmarked. Automated language-selection tests do not prove model fluency.
- Voice recognition, speech output and Discord voice transport are not implemented.

### Memory

- Automatic memory candidates are filtered and deduplicated.
- Retrieved memory context excludes known low-value automatic conversational filler without deleting or rewriting stored records.
- Manually saved memories remain preserved by the retrieval selector.
- These changes do not replace live multi-account privacy acceptance on a disposable server.

### Administrator dashboard and modules

- The administrator dashboard and secret-free module-status endpoint are implemented.
- Module status reports configuration and control-plane information; it is not a live worker-health monitor.
- Server-level module switches remain Pterodactyl Egg environment settings. Configuration changes that require a process restart must be applied through the Panel and restarted separately.
- Ordinary users must not gain access to administrator routes or diagnostics.

### Session-cookie security

- Secure session cookies default to enabled and are managed in Orinoco Settings → Privacy & security.
- Keep them enabled for HTTPS deployments.
- Disabling them is only a local/disposable plain-HTTP staging exception; never disable them on a public production endpoint.
- Changes require restarting Orinoco through Pterodactyl.

### Health aggregation

- `orinoco/health.py` implements a pure, provider-neutral aggregation helper with freshness validation, bounded output and metadata allowlisting.
- It does not yet poll components, receive worker heartbeats, run an independent watchdog, or deliver alerts.
- See [Self-Health Monitoring](SELF_HEALTH.md) for the exact boundary.

### Model performance

- Ollama's reported prompt-token count, reply-token count and evaluation durations are captured after the primary assistant model call.
- The administrator diagnostics view exposes recent samples, averages and per-reply figures.
- History is held in process memory and bounded to the latest 20 records. It resets when the process restarts.
- Only allowlisted timing/count/model metadata is retained; prompts, replies, account IDs and conversation IDs are not part of the performance record.
- Model-call timing does not represent total user wait time: queue waiting and context preparation are excluded. There is no first-token latency measurement because the current Ollama call is non-streaming.
- This is a lightweight operational indicator, not a benchmark or an independent watchdog.

## Documentation corrections made in this refresh

- Removed the old Discord staging image from the README as a current-build recommendation. That image was built from `75eadab54fa58aba3d48ad1a1445b748539b2ad2` and predates the seven merges.
- Recorded the exact current main SHA and all three successful main-branch workflow results.
- Added the administrator performance panel to the documented feature set.
- Corrected the self-health page: aggregation primitives are implemented, while active monitoring/watchdog functionality remains planned.
- Added this audit page as the source of truth for the post-merge snapshot.

## Outstanding work and release gates

1. Publish a fresh immutable image from the accepted main commit only after deciding to publish; record the digest and verify anonymous GHCR pulls.
2. Provision a separate disposable staging server when ready. Import/test the Egg there; do not touch the existing game server.
4. Complete the web-only Panel acceptance checklist first, with Discord disabled. Verify first-admin setup, login/session/CSRF, language, memory privacy, dashboard permissions, diagnostics/support ZIP privacy, performance metrics, persistence, backup/restore and rollback.
5. Test Discord separately using a dedicated staging bot and private test guild. Mention-only and natural-participation policies require explicit acceptance. Processing acknowledgements remain outstanding under [issue #56](https://github.com/lcswolf/orinoco-ai/issues/56).
6. Run the local Welsh/English model-quality benchmark and real-browser checks on mobile and desktop.
7. Continue the separate roadmap work: self-health monitoring/watchdog, approval and permissions engine, adaptive incident scheduler, tenant-safe knowledge base/runbooks, hosting support and safe configuration editing. These are not delivered merely because their design documents or issues exist.

## Safety boundaries

- No VPS provisioning, image publication, production deployment, secret changes or game-server operations are included in this audit.
- A green GitHub workflow proves only the checks that workflow actually runs. It does not prove live Pterodactyl/Wings compatibility, public registry access, real browser behaviour, model quality or resource fit on the intended VPS.
- The current documented target of approximately 4 vCPU / 6 GiB RAM remains a planning assumption until measured on a disposable host.


## Latest repository snapshot (2 December 2026)

**Current `main`:** `3af8f6c1a51ccae57c4d455faa9053cda7faab3d` (PR #122 finalized the branch-audit documentation; PRs #117, #119 and #121 are also merged).

- Main Python tests passed on the post-PR #122 documentation-only commit: [run 46850717109](https://github.com/lcswolf/orinoco-ai/actions/runs/46850717109).
- All three CodeQL analyses passed on that commit: [run 46850716339](https://github.com/lcswolf/orinoco-ai/actions/runs/46850716339).
- The container build passed on the preceding code commit `ddf28e902069342ed0ae8f5bbf89a15fdc2c5de8`: [run 46840064290](https://github.com/lcswolf/orinoco-ai/actions/runs/46840064290). PRs #121 and #122 changed documentation only.
- PR #117 Welsh language detection is merged; its PR tests, CodeQL and container build passed, and main post-merge tests/build passed ([tests 46839472309](https://github.com/lcswolf/orinoco-ai/actions/runs/46839472309), [build 46839472027](https://github.com/lcswolf/orinoco-ai/actions/runs/46839472027)).
- PR #119 Pastebin diagnostics sharing is merged. Its reviewed head passed 681 Python tests ([run 46839613473](https://github.com/lcswolf/orinoco-ai/actions/runs/46839613473)), CodeQL and container build/smoke test ([run 46839613722](https://github.com/lcswolf/orinoco-ai/actions/runs/46839613722)). The exact preview is signed for the admin and snapshot, with a 10-minute expiry; publish does not regenerate volatile diagnostics.
- The latest published beta remains based on PR #116 source commit `3e4ad82ea97d06181d4fa68c120c4da368300440`, digest `sha256:3a011fbdd3506735214e7d9d562f8b6a31db66425268ab923b54ad611206d290`. It predates PR #118, #117 and #119; merging source does not automatically publish a beta.
- Repository inventory after PR #122: **113 branches**, **6 open PRs** (Dependabot #81–#86). **90 branch refs** exactly match merged PR head SHAs and are documented as safe cleanup candidates; two additional no-open-PR branches were verified to be ancestors of main (5 and 96 commits behind).
- See [Repository Housekeeping](REPOSITORY_HOUSEKEEPING.md) and the [exact branch cleanup candidate list](BRANCH_CLEANUP_CANDIDATES_2026-12-02.md). No branch refs were deleted by this audit.
- Live disposable Pterodactyl/Wings, Discord gateway, public GHCR pull, recovery and production security acceptance remain outstanding. Orinoco is not production-ready.
