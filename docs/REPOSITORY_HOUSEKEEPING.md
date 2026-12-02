# Repository housekeeping

**Inventory date:** 2 December 2026  
**Repository:** `lcswolf/orinoco-ai`  
**Default branch:** `main`

## Current source of truth

- `main`: `a015b1c68f64009ba1fc07871121d39b38bffc4d`.
- The latest merged feature is PR #118, privacy-safe inference failure diagnostics.
- Main-branch Python tests passed: [workflow 46780425857](https://github.com/lcswolf/orinoco-ai/actions/runs/46780425857).
- Main-branch container build passed: [workflow 46780425980](https://github.com/lcswolf/orinoco-ai/actions/runs/46780425980).
- The published beta image is older than current main; see [Project Status](PROJECT_STATUS.md). A source merge is not an image publication or deployment.

## Inventory snapshot

The pre-cleanup GitHub inventory, captured before creating this documentation branch and PR #120, returned 110 branches across two pages and 8 open pull requests. The documentation branch and its PR are not included in those baseline counts:

| PR | Branch | Current state |
| --- | --- | --- |
| [#119](https://github.com/lcswolf/orinoco-ai/pull/119) | `feat/pastebin-diagnostics-publishing` | Pastebin diagnostics sharing; tests and container build passed; not merged |
| [#117](https://github.com/lcswolf/orinoco-ai/pull/117) | `fix/welsh-language-detection` | Container build passed; one Python test currently fails |
| [#86](https://github.com/lcswolf/orinoco-ai/pull/86) | Dependabot aiohttp | Open; review CI and lockfile compatibility |
| [#85](https://github.com/lcswolf/orinoco-ai/pull/85) | Dependabot uvicorn | Open; review CI and lockfile compatibility |
| [#84](https://github.com/lcswolf/orinoco-ai/pull/84) | Dependabot httpx | Open; review CI and lockfile compatibility |
| [#83](https://github.com/lcswolf/orinoco-ai/pull/83) | Dependabot pip-audit | Open; review CI and lockfile compatibility |
| [#82](https://github.com/lcswolf/orinoco-ai/pull/82) | Dependabot pypdf | Open; review CI and lockfile compatibility |
| [#81](https://github.com/lcswolf/orinoco-ai/pull/81) | Dependabot docker/login-action | Open; review CI and lockfile compatibility |

### Duplicate / empty branch identified

`feat/pastebin-diagnostic-sharing` points to the same commit as `main` (`a015b1c68f64009ba1fc07871121d39b38bffc4d`) and has no open PR. It contains no distinct changes at this snapshot. The actual Pastebin implementation is on `feat/pastebin-diagnostics-publishing` in PR #119.

This duplicate is a cleanup candidate. Do not delete it until its current SHA and lack of an associated open PR are rechecked immediately before deletion.

### Expanded branch-to-PR classification

A second inventory pass matched the branch listing against all available pull-request records (including closed PRs):

| Classification | Branch refs | Interpretation |
| --- | ---: | --- |
| Branches associated with merged PRs | 85 | Likely cleanup candidates, but verify the branch tip has no unique post-merge commits before deletion |
| Branches associated with closed, unmerged PRs | 10 | Preserve until each is checked for superseding work and unique commits |
| Branches associated with open PRs | 9 | Keep; includes this documentation PR #120 |
| Branches with no PR record | 7 | Includes `main`; investigate the other six individually |

The initial inventory table above records the 110-branch / 8-open-PR state before this documentation branch and PR #120 were created. The current count after opening PR #120 is 111 branches and 9 open PRs. These numbers are snapshots and should be refreshed before any deletion.

The 85 merged-PR branches are not automatically safe to delete: squash/rebase merges and later branch commits can mean the branch tip differs from the integrated source. The connector used for this audit does not expose a branch-delete action, so no branch was deleted. Use GitHub's branch page after reviewing the exact branch and comparison with `main`.

## Safe branch classification

Every non-main branch must be placed into one of these groups before removal:

1. **Open PR** — keep until the PR is merged or explicitly closed as superseded.
2. **Merged into main** — compare the branch tip with main; delete only after confirming no unique commits or unmerged follow-up work.
3. **Superseded duplicate** — identify the replacement PR/branch and confirm the old branch has no unique commits.
4. **Unmerged useful work** — retain and either reopen/rebase into a focused PR or document why it is parked.
5. **Stale/unknown** — preserve until commit comparison and issue/PR history establish that it is safe to remove.

A branch name, age or lack of an open PR is not sufficient evidence for deletion. Several branches have similarly named `docs/`, `feature/`, `feat/`, `fix/` and rebased variants; compare commit ancestry and changed files before classifying them.

## Pull request workflow

- Keep one PR per coherent feature or fix.
- Avoid parallel PRs that modify the same implementation area unless the dependency is explicit.
- Record PR dependencies in the description and merge in dependency order.
- Require Python tests, frontend syntax checks, dependency audit, container build and startup smoke checks where applicable.
- Re-run checks after conflict resolution or any head commit change.
- Merge only the exact reviewed head SHA with passing required checks.
- After merge, verify main-branch checks and update Project Status, README and relevant operator guides.
- Publish a new immutable beta image separately; do not imply that merge means deployment.

## Documentation ownership

| Document | Must describe |
| --- | --- |
| `README.md` | Current project state, current source commit, latest published image and main entry points |
| `docs/PROJECT_STATUS.md` | Implemented vs planned features, release gates, current verified snapshot |
| `docs/POST_MERGE_AUDIT.md` | Auditable commit, CI, image and deployment evidence |
| `docs/USER_GUIDE.md` | Only user/operator steps available in the current source or explicitly labelled preview |
| `docs/PTERODACTYL_TEST_PLAN.md` | Live acceptance evidence; never mark source-inspection-only checks as passed |
| `docs/DIAGNOSTICS.md` | Actual diagnostic contents, privacy boundaries, sharing behaviour and fallback steps |
| `docs/LANGUAGE_SUPPORT.md` | Language selection behaviour separately from local-model quality claims |
| `docs/DISCORD_STAGING.md` | Live gateway acceptance and account/channel privacy checks |

When a feature is only in an open PR, label it as pending and do not describe it as available in the released image.

## Cleanup sequence

1. Keep `main` as the only integration baseline.
2. Finish/review PR #119 and fix PR #117's failing test.
3. Review Dependabot PRs one at a time, including regenerated hash-locked dependency files and full CI.
4. Build a complete branch-to-PR/issue/commit inventory; compare every remaining branch with `main`.
5. Close only genuinely superseded PRs with a clear replacement reference.
6. Delete only branches classified as merged or superseded after rechecking the exact SHA.
7. Re-run repository tests/audits and update this inventory after cleanup.

**No branch deletion is recorded by this audit.** The inventory is deliberately non-destructive; branches whose purpose is not yet established remain available.
