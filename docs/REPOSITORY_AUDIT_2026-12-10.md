# Repository audit — 10 December 2026

**Repository:** `lcswolf/orinoco-ai`  
**Default branch:** `main`  
**Audited main commit after PR #222:** `73a02c0cf540314c74a60ca1431d5cea864fff22`

## Summary

- The repository is active and not archived.
- `main` is the source of truth at PR #222.
- At the initial audit snapshot, PR #222 was the only open pull request. It has since passed all checks and merged; PR #223 is the documentation refresh and PR #224 is the credential-key diagnostics change.
- The repository has **211 branch refs** across the GitHub branch listing (100 + 100 + 11, including `main`). Most are historical task branches. Branch age alone is not a safe deletion criterion.
- Main-branch Python tests, CodeQL Python/JavaScript/Actions and container build/startup smoke checks passed for `73a02c0` after PR #222 merged. The previous beta publication passed for `046409f`; no beta has yet been published from `73a02c0`.
- The current beta is published; this is not a production release or live deployment.

## Main branch and published beta

Main commit: `73a02c0cf540314c74a60ca1431d5cea864fff22` (PR #222).

Published image:
- Mutable beta tag: `ghcr.io/lcswolf/orinoco-ai:latest-beta`
- Immutable tag: `ghcr.io/lcswolf/orinoco-ai:sha-046409ff5d753678a85c64e8ba7734572bf40b51`
- Digest: `sha256:0c536b8ad20fb0627b1b41200f5b027a9484dcb6bf567dac73ecc59b2ee7f883`
- Publish workflow: [run 48609865377](https://github.com/lcswolf/orinoco-ai/actions/runs/48609865377)

This image includes merged PRs #211, #217, #218 and #221. It does not include merged PR #222. The publish workflow is manual and has not yet been run for the new main commit.

## Pull request review

| PR | State | Audit disposition |
|---|---|---|
| #224 — Diagnose credential encryption key selection safely | Open | Keep open until latest-head tests and CodeQL pass; the change is diagnostic-only and must not rotate or replace keys. |
| #223 — Refresh repository audit and release baseline | Open | Update this documentation against the merged #222 source and clearly distinguish the old published beta from the current main commit. |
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

- README and Project Status contained stale source/image references to the PR #218-era commit `7c1cb32`. This audit prepares an update to the current source and beta digest.
- The older pre-release audit is explicitly historical; its old run numbers are not current validation.
- The 2 December branch-cleanup list is historical and should remain as a dated record, not be silently rewritten as a current inventory.
- Voice dependencies remain optional and are intentionally excluded from the default Discord text worker; voice is not implemented.
- Main CI and publication success do not establish live Discord gateway, Pterodactyl/Wings, WHMCS, public website, browser or backup/restore acceptance.

## Remaining release gates

1. Complete PR #224 checks and review its key-selection diagnostics; do not rotate or replace a key without verifying every stored ciphertext.
2. Publish a new immutable beta from `73a02c0` using the manual beta workflow after the release decision.
3. Verify the new image digest and pull it on the disposable Pterodactyl test instance.
4. Retest Discord general questions, customer account linking, server inventory, runtime-health questions, duplicate/fallback replies and owner-confirmed public sharing.
5. Complete disposable Panel/Wings and WHMCS/website acceptance.
6. Keep production untouched and customer power actions disabled until the full acceptance gate passes.
