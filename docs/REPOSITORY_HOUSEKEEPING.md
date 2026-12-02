# Repository housekeeping

**Inventory date:** 2 December 2026  
**Repository:** `lcswolf/orinoco-ai`  
**Default branch:** `main`

## Current source of truth

- `main`: `ddf28e902069342ed0ae8f5bbf89a15fdc2c5de8`.
- PR #118 privacy-safe inference diagnostics, PR #117 Welsh language detection and PR #119 Pastebin diagnostics sharing are merged.
- Main Python tests passed: [run 46840064432](https://github.com/lcswolf/orinoco-ai/actions/runs/46840064432).
- Main CodeQL analysis passed: [run 46840063580](https://github.com/lcswolf/orinoco-ai/actions/runs/46840063580).
- Main container build passed: [run 46840064290](https://github.com/lcswolf/orinoco-ai/actions/runs/46840064290). All main Python tests, CodeQL analyses and the container build passed.
- PR #119 validation: 681 Python tests passed ([run 46839613473](https://github.com/lcswolf/orinoco-ai/actions/runs/46839613473)); container build and smoke test passed ([run 46839613722](https://github.com/lcswolf/orinoco-ai/actions/runs/46839613722)); CodeQL passed on reviewed head `5fa834bbdb9d2e5cfca9c968f421687c611340a7`.
- PR #117 validation: Python tests, container build and CodeQL passed on head `a93be9ff576596a74eab34f707e2f1262f076a6e`; main post-merge tests/build passed in [46839472309](https://github.com/lcswolf/orinoco-ai/actions/runs/46839472309) and [46839472027](https://github.com/lcswolf/orinoco-ai/actions/runs/46839472027).
- The published beta is still based on PR #116 source commit `3e4ad82ea97d06181d4fa68c120c4da368300440`; merges do not automatically publish a new beta.

## Current branch and PR inventory

- **111 branch refs** were present in the audit baseline before this documentation branch was created. The current count is **112** including this PR #121 branch.
- **7 open pull requests** after opening PR #121: this documentation PR plus six Dependabot updates (#81–#86); no feature/fix PR remains open.
- 103 closed PR records were reviewed; 91 were merged.
- **88 branch refs** currently have a tip SHA exactly matching a merged PR head SHA, with no open PR using that branch as its head. These are safe merged-PR deletion candidates after a final UI check.
- Two additional no-open-PR branches were compared directly with main and have zero commits ahead: `feat/pastebin-diagnostic-sharing` (2 behind) and `feat/minecraft-chat-and-manual-ping` (93 behind; same tip as `feat/connect-minecraft-ping-to-chat`).

See [the exact branch cleanup candidate list](BRANCH_CLEANUP_CANDIDATES_2026-12-02.md) for branch names, PR numbers and SHAs. The cleanup report's 111-branch baseline excludes the documentation branch for this report; do not delete the active PR #121 branch.

## Keep

- `main`.
- All six open Dependabot PR branches until their individual updates are reviewed and merged or closed.
- Any branch not included in the exact candidate list. Preserve closed-but-unmerged work, branches with unique commits, and unknown branches until their history is understood.

## Safe branch classification

Every non-main branch must be placed into one of these groups before removal:

1. **Open PR** — keep until the PR is merged or explicitly closed as superseded.
2. **Merged PR head** — exact head SHA matches a merged PR; safe deletion candidate after confirming no open PR references it.
3. **Ancestor/duplicate** — compare reports zero commits ahead of main; safe candidate only after confirming no open PR or unique work.
4. **Unmerged useful work** — retain and either reopen/rebase into a focused PR or document why it is parked.
5. **Stale/unknown** — preserve until commit comparison and issue/PR history establish that it is safe to remove.

A branch name, age or lack of an open PR is not sufficient evidence for deletion. Several branches have similarly named or rebased variants; compare commit ancestry and changed files before classifying them.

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

1. Review [the exact merged branch candidates](BRANCH_CLEANUP_CANDIDATES_2026-12-02.md).
2. Recheck each PR is still merged and no open PR references the branch as head or base.
3. Delete only the branch refs listed as safe candidates; preserve all other branches.
4. Review Dependabot PRs one at a time, including regenerated hash-locked dependency files and full CI.
5. Enable **Settings → General → Pull Requests → Automatically delete head branches** to prevent future merged PR branches accumulating.
6. Re-run the branch/PR inventory after cleanup and refresh this document.

**No branch deletion is recorded by this audit.** The available GitHub connector does not expose a branch-delete action; the exact candidates are documented for a manual GitHub cleanup pass. Branch state can change after this snapshot.
