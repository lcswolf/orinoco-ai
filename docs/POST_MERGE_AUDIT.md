# Post-merge repository audit

## Latest follow-up (29 November 2026)

The earlier audit baseline above is historical. PR #78 (documentation refresh) and PR #79 (staging image reference corrections) have since been merged; the current main commit is `cfdef270b1e115970e2265913428be0ddf36063d`.

- Main Python test workflow: **passed**, [run 46322680577](https://github.com/lcswolf/orinoco-ai/actions/runs/46322680577).
- CodeQL Python, JavaScript/TypeScript and Actions: **all passed**, [run 46322680601](https://github.com/lcswolf/orinoco-ai/actions/runs/46322680601).
- Fresh immutable staging image: **published**, [workflow 46322723250](https://github.com/lcswolf/orinoco-ai/actions/runs/46322723250).
- Image: `ghcr.io/lcswolf/orinoco-ai:staging-discord-cfdef270b1e115970e2265913428be0ddf36063d`.
- OCI digest: `sha256:2d7d8795c448e6295e8b16705187147837677a3ff9d0210985888de8b75e237d`.

This image is staging-only. It has not been deployed or tested on a live Panel/Wings host. Anonymous GHCR pull verification, the web-only Panel acceptance pass and the subsequent isolated Discord gateway test remain release gates. The older image references and workflow statements in the historical baseline section above describe the state at that earlier point and must not be read as the current image instruction.

The next safe step remains a separate disposable staging host when the project owner is ready. Do not alter the existing game server.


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

- The Egg exposes `ORINOCO_COOKIE_SECURE`, defaulting to `true`.
- Keep it enabled for HTTPS deployments.
- Disabling it is only a local/disposable plain-HTTP staging exception; never disable it on a public production endpoint.
- Changing the Panel variable requires a separate restart of the disposable Orinoco server.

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

**Current `main`:** `a015b1c68f64009ba1fc07871121d39b38bffc4d` (PR #118 merged).

- Main Python tests: **passed**, [run 46780425857](https://github.com/lcswolf/orinoco-ai/actions/runs/46780425857).
- Main container build: **passed**, [run 46780425980](https://github.com/lcswolf/orinoco-ai/actions/runs/46780425980).
- Latest published beta: PR #116 source commit `3e4ad82ea97d06181d4fa68c120c4da368300440`, digest `sha256:3a011fbdd3506735214e7d9d562f8b6a31db66425268ab923b54ad611206d290`. This image predates PR #118.
- PR #119 Pastebin diagnostics sharing: open; Python tests and container build passed on head `0483fe999664524996c537e029c78ed6a8782b3b`. Not merged or published.
- PR #117 Welsh language detection: open; container build passed, but one Python test fails for the explicit request “Cymraeg, os gwelwch yn dda!”. Not merged.
- Repository inventory: 110 branches across two API pages; 8 open pull requests (PRs #119, #117 and six Dependabot updates). This is a point-in-time inventory, not a claim that every remaining branch is obsolete.

### Housekeeping decisions

The branch inventory contains multiple historical documentation, feature, fix and performance branches, including several similarly named or rebased variants. Preserve them until each is compared with `main` and its associated PR/issue. Do not delete a branch merely because it has no open PR. The branch `feat/pastebin-diagnostic-sharing` currently points to the exact same commit as `main` and has no open PR; it is an empty duplicate, not the Pastebin implementation. The implementation is on `feat/pastebin-diagnostics-publishing` in PR #119.

Use [Repository Housekeeping](REPOSITORY_HOUSEKEEPING.md) for the branch inventory, classification rules and cleanup sequence. The remaining deployment status is unchanged: no production-readiness claim until disposable Pterodactyl/Wings, Discord gateway, security and recovery acceptance are recorded.
