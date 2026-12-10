# Repository audit — 10 December 2026

**Repository:** `lcswolf/orinoco-ai`  
**Default branch:** `main`  
**Audited main commit after PR #225:** `c508363332dcf41b0830d523940ac79bff5f6cfe`

## Summary

- The repository is active and not archived.
- `main` is the source of truth at PR #225.
- PRs #222, #224, #223 and #225 are now merged. No open pull requests remained at this snapshot.
- The initial audit observed **212 branch refs** (100 + 100 + 12, including `main`); this is a dated count, not a current inventory after subsequent branch creation. Most are historical task branches. Branch age alone is not a safe deletion criterion.
- Main-branch Python tests and all three CodeQL analyses passed for `73a02c0` after PR #222 merged. PR #224 then passed 969 Python tests (6 warnings), all CodeQL analyses and container build/startup smoke checks before merging as `edb4b68`. PR #223 was documentation-only. PR #225 corrected staging-only image tags and passed all five PR checks. Post-merge Python and CodeQL checks on `c508363` were still running at this snapshot. The published beta workflow run for `046409f` succeeded; no beta has been published from current main.
- The current beta is published; this is not a production release or live deployment.

## Main branch and published beta

Main commit: `c508363332dcf41b0830d523940ac79bff5f6cfe` (PR #225).

Published image:
- Mutable beta tag: `ghcr.io/lcswolf/orinoco-ai:latest-beta`
- Immutable tag: `ghcr.io/lcswolf/orinoco-ai:sha-046409ff5d753678a85c64e8ba7734572bf40b51`
- Digest: `sha256:0c536b8ad20fb0627b1b41200f5b027a9484dcb6bf567dac73ecc59b2ee7f883`
- Publish workflow: [run 48609865377](https://github.com/lcswolf/orinoco-ai/actions/runs/48609865377)

This image includes merged PRs #211, #217, #218 and #221. It does not include merged PRs #222 or #224. PR #223 changes documentation and PR #225 changes only the staging publish workflow. The separate beta publish workflow is manual and has not yet been run for current main.

## Pull request review

| PR | State | Audit disposition |
|---|---|---|
| #225 — Use generic commit-specific staging image tags | Merged | Staging-only workflow correction; all five PR checks passed. No image was published by this PR. |\n| #224 — Diagnose credential encryption key selection safely | Merged | Passed 969 Python tests, all CodeQL analyses and container build/startup smoke checks; diagnostic-only and does not rotate or replace keys. |
| #223 — Refresh repository audit and release baseline | Merged | README, project status and dated repository audit refreshed. |
| #222 — Fix Discord Orinoco runtime status replies | Merged | Latest-head Python tests, all CodeQL analyses and container build/startup smoke checks passed before merge; post-merge checks also passed on `73a02c0`. |
| #221 — Owner-confirmed server sharing | Merged | Included in main and the current beta. |
| #220 — Discord linking and credential staging documentation | Merged | Included in main. |
| #219 — Combined dependency refresh | Merged | Included in main. |
| #218 — Integration credential status loading | Merged | Included in main. |
| #217 — Admin credential encryption setup | Merged | Included in main. |
| #211 — Discord-native Pterodactyl linking | Merged | Included in main. |
| #210 — Direct Pterodactyl linking feature request | Closed as completed | Superseded by merged PR #211; live acceptance remains tracked separately. |

Closed, unmerged historical PRs are not automatically reopened or merged. Their branch tips must be compared with current main and their changed files reviewed before deciding whether any unique work is still valuable.

## Branch housekeeping

The existing `BRANCH_CLEANUP_CANDIDATES_2026-12-02.md` and `REPOSITORY_HOUSEKEEPING.md` are historical snapshots. They must not be treated as a current complete deletion list.

Safe cleanup policy:
1. Keep `main` and every branch used by an open PR.
2. Delete a branch only after confirming its exact tip is the head of a merged PR, or a compare against main proves it contains no unique commits, and no open PR uses it.
3. Preserve closed-but-unmerged branches with unique commits until the changes are explicitly classified as superseded or parked.
4. Preserve unknown branches until their history and PR links are checked.
5. Enable automatic deletion of merged PR head branches in GitHub repository settings to prevent further accumulation.

**Cleanup limitation:** the connected GitHub actions available for this audit can inspect branches and update files/PRs, but do not expose a branch-ref deletion action or repository-settings mutation. No branch refs were deleted and no repository settings were changed during this audit. Use the exact branch comparison and deletion policy above for a deliberate GitHub UI cleanup pass.

## Documentation and release findings

- README, Project Status and this audit have been reconciled to current main `c508363`; the published beta baseline remains separately identified as `046409f`.
- The older pre-release audit is explicitly historical; its old run numbers are not current validation.
- The 2 December branch-cleanup list is historical and should remain as a dated record, not be silently rewritten as a current inventory.
- Voice dependencies remain optional and are intentionally excluded from the default Discord text worker; voice is not implemented.
- Main CI and publication success do not establish live Discord gateway, Pterodactyl/Wings, WHMCS, public website, browser or backup/restore acceptance.

## Remaining release gates

1. After current-main CI passes, publish a new immutable beta from `c508363` using the manual beta workflow.
3. Verify the new image digest and pull it on the disposable Pterodactyl test instance.
4. Retest Discord general questions, customer account linking, server inventory, runtime-health questions, duplicate/fallback replies and owner-confirmed public sharing.
5. Complete disposable Panel/Wings and WHMCS/website acceptance.
6. Keep production untouched and customer power actions disabled until the full acceptance gate passes.
