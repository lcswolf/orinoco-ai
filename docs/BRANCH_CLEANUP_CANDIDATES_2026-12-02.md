# Branch cleanup candidates — 2 December 2026

**Audited against main:** `3af8f6c1a51ccae57c4d455faa9053cda7faab3d`  
**Snapshot after PR #122:** 113 branch refs; 6 open pull requests (Dependabot #81–#86).

This audit was refreshed after PR #122 merged into main. At this snapshot there were 113 branch refs and 6 open PRs (Dependabot #81–#86). The follow-up documentation branch for this refresh is created after the snapshot and intentionally excluded; preserve it until merged.

This is a reviewed deletion candidate list, not an automated deletion. Each branch below currently has an exact tip SHA matching the head SHA of a merged pull request, and no open pull request currently uses that branch as its head. The merged PR's changes have already been integrated. Deleting these branch refs does not delete `main` or remove the merged code.

## Exact merged-PR branch heads

These 90 branches are safe candidates to delete after a final GitHub UI check that the PR is still merged and no open PR references the branch.

| Branch | Merged PR | Branch tip SHA |
|---|---:|---|
| `feature/panel-first-bootstrap` | [#6](https://github.com/lcswolf/orinoco-ai/pull/6) | `8872a14ebcd37b783f107341d3cf41b90569dbcc` |
| `feature/welsh-english-language-support` | [#8](https://github.com/lcswolf/orinoco-ai/pull/8) | `4fe0ebb2497ac4690e1dfb95a31a1030748d13cc` |
| `audit/model-startup-recovery-tests` | [#9](https://github.com/lcswolf/orinoco-ai/pull/9) | `2880875b852e47697e946220e388d7cf1e6a1080` |
| `feature/privacy-safe-diagnostics` | [#11](https://github.com/lcswolf/orinoco-ai/pull/11) | `666cdbf689ea24798de4902b7fdb41c2c0c8ae25` |
| `docs/test-vps-one-hour-runbook` | [#12](https://github.com/lcswolf/orinoco-ai/pull/12) | `546fa0c57df84747fc019c6abe310df0aa9c8230` |
| `ci/manual-ghcr-publish` | [#13](https://github.com/lcswolf/orinoco-ai/pull/13) | `dddd44996a52b2c014e897ee295387f95ecdafd9` |
| `docs/published-image-test-gate` | [#14](https://github.com/lcswolf/orinoco-ai/pull/14) | `59346bc0dc4fbebdbd6d8c85a1224b23093cd978` |
| `docs/test-runbook-final-config` | [#15](https://github.com/lcswolf/orinoco-ai/pull/15) | `b0518b1a7c9a3c0231df1aae4457b378b14a37b1` |
| `feature/optional-orinoco-backup-scheduler` | [#17](https://github.com/lcswolf/orinoco-ai/pull/17) | `1150264c5a0522f1c6c9ddee1014b00a3f48483b` |
| `feature/admin-identity-configuration` | [#18](https://github.com/lcswolf/orinoco-ai/pull/18) | `eea2b8f80bc2b61766218524392b1cf4eeea84c6` |
| `docs/readme-documentation-refresh` | [#19](https://github.com/lcswolf/orinoco-ai/pull/19) | `2ececee7bfb76c393211213092035a2fa1042f92` |
| `docs/standalone-docker-compose` | [#20](https://github.com/lcswolf/orinoco-ai/pull/20) | `00b15ed064a6c3bd93b259d939159cb5da5f50d2` |
| `maintenance/compose-validation-and-status` | [#21](https://github.com/lcswolf/orinoco-ai/pull/21) | `f6fa02824921c7a89aded33d7aab1e82b1e712cd` |
| `fix/unknown-client-throttle-fallback` | [#22](https://github.com/lcswolf/orinoco-ai/pull/22) | `1b8a7a9e489bb4aa4d37c74320acfcdb531a34d7` |
| `fix/production-unknown-throttle-endpoints` | [#24](https://github.com/lcswolf/orinoco-ai/pull/24) | `29c72c3eb5ecbb44891cd5fbc49ce986fca0eae3` |
| `feature/container-resource-detection` | [#25](https://github.com/lcswolf/orinoco-ai/pull/25) | `591d1c69b7b149013e7fe416d33b2e8e42afe19b` |
| `feature/admin-identity-profile` | [#26](https://github.com/lcswolf/orinoco-ai/pull/26) | `11f30ce06d7faa8aac9673804f2ed87afb87d85c` |
| `docs/refresh-status-after-identity-and-resources` | [#27](https://github.com/lcswolf/orinoco-ai/pull/27) | `65f008f0c0852b938d348653f40cc7511d43ceed` |
| `fix/csrf-protect-support-bundle` | [#28](https://github.com/lcswolf/orinoco-ai/pull/28) | `bae691f23d89d6c0e8641fd6d11671a7065614cc` |
| `ci/audit-development-dependencies` | [#29](https://github.com/lcswolf/orinoco-ai/pull/29) | `241dd67dab2717b5bef84333cc3cd38d6ecb57c2` |
| `docs/refresh-panel-and-project-status-after-pr29` | [#30](https://github.com/lcswolf/orinoco-ai/pull/30) | `915a55ab48f851bba0ed4041d92b54b28483f92e` |
| `ci/audit-development-dependencies-in-lock-workflow` | [#31](https://github.com/lcswolf/orinoco-ai/pull/31) | `f07d822d5b6210a44f174bcfa44a957854f62a15` |
| `docs/status-sync-after-pr31` | [#32](https://github.com/lcswolf/orinoco-ai/pull/32) | `aeaf7e3b5410a93ae48a962c01e1d2cc7e13dba0` |
| `docs/security-audit-status-2026-11-27` | [#33](https://github.com/lcswolf/orinoco-ai/pull/33) | `c32159bee3032bde625c76cc366d703ee8455390` |
| `security/chunked-request-body-limit` | [#34](https://github.com/lcswolf/orinoco-ai/pull/34) | `6dc08ae6651b343c3e82d3297fd06916f2a0e806` |
| `docs/status-sync-after-body-limit` | [#35](https://github.com/lcswolf/orinoco-ai/pull/35) | `62b5d5b7e0eb8fd3b488c6c49d4afa1ec5fa3ff3` |
| `security/session-secret-permissions` | [#36](https://github.com/lcswolf/orinoco-ai/pull/36) | `9a4b2a7eb820d63a45235768f83c60d9354bce65` |
| `security/bound-backup-decryption` | [#38](https://github.com/lcswolf/orinoco-ai/pull/38) | `65cccbc83a58892397808ca21e47bf53b32a844b` |
| `docs/audit-status-refresh` | [#39](https://github.com/lcswolf/orinoco-ai/pull/39) | `8d5abfc66951ac0fab80c788647cdcf37928b57b` |
| `feat/privacy-safe-diagnostics` | [#40](https://github.com/lcswolf/orinoco-ai/pull/40) | `eaa60ca90cd2030e17e784a9d15d7ab3a02743a2` |
| `docs/linode-disposable-test-runbook` | [#41](https://github.com/lcswolf/orinoco-ai/pull/41) | `9c4c795fca1b6d3a16062e9fb1838079dd8168e4` |
| `feat/support-bundle-runtime-metadata` | [#42](https://github.com/lcswolf/orinoco-ai/pull/42) | `8c9db052aca6d84dbb50ec00c2c041d288d53b97` |
| `fix/compose-trusted-proxy-forwarding` | [#43](https://github.com/lcswolf/orinoco-ai/pull/43) | `92210a5bc5cfd0d5e84623f26970339b9d30c25d` |
| `docs/refresh-pre-release-audit-main-cbfe100` | [#44](https://github.com/lcswolf/orinoco-ai/pull/44) | `8a7cb4bb7a59f8898123b52c90d7710d08d6f108` |
| `docs/clarify-pre-release-audit-baseline` | [#45](https://github.com/lcswolf/orinoco-ai/pull/45) | `1c5ca129ae175fcc11436025fee7b5968a4af4c9` |
| `docs/panel-test-plan-image-preflight` | [#46](https://github.com/lcswolf/orinoco-ai/pull/46) | `79e117367167c5451c023f388f540ebf38bebbf6` |
| `chore/pin-egg-to-verified-ghcr-image` | [#47](https://github.com/lcswolf/orinoco-ai/pull/47) | `6714c9ef48ebe5b72b13e1484e3253bdac250ff4` |
| `docs/discord-integration-design` | [#48](https://github.com/lcswolf/orinoco-ai/pull/48) | `8509eaa229c73f665a99479c3ff686accaf72d05` |
| `feat/shared-chat-generation-service` | [#49](https://github.com/lcswolf/orinoco-ai/pull/49) | `ff5712045a09390ada88ca0f390a43b2358f76f6` |
| `feat/shared-chat-context-builder` | [#50](https://github.com/lcswolf/orinoco-ai/pull/50) | `0ebc092693043a204e251e88861e7d53a36d7cb9` |
| `feat/transport-neutral-chat-turn` | [#51](https://github.com/lcswolf/orinoco-ai/pull/51) | `ffaf5338ddd3ed3a6ca5472cf392dc68a50951bf` |
| `feat/discord-account-linking-and-channel-policy` | [#52](https://github.com/lcswolf/orinoco-ai/pull/52) | `b94972bb5d48dca179828e89aa1e65efa4451c64` |
| `chore/optional-discord-dependency-lock` | [#53](https://github.com/lcswolf/orinoco-ai/pull/53) | `82aa62850d2efa80e764ddf46bc97b81642374cc` |
| `feat/discord-text-worker` | [#54](https://github.com/lcswolf/orinoco-ai/pull/54) | `cd76d8c154d12884b2ba08508f41ec24c6ceb6fc` |
| `chore/discord-staging-image` | [#55](https://github.com/lcswolf/orinoco-ai/pull/55) | `a46488536f601f2882a45ae0a2b5a2b18cba838f` |
| `docs/discord-staging-status-refresh` | [#57](https://github.com/lcswolf/orinoco-ai/pull/57) | `bc51489376947a188d3ca0274abae0dd2d8c63da` |
| `feat/pterodactyl-customer-client-link` | [#60](https://github.com/lcswolf/orinoco-ai/pull/60) | `72b023a2d92f4fafc40725d097856749d0383a30` |
| `docs/approval-engine-contract` | [#66](https://github.com/lcswolf/orinoco-ai/pull/66) | `a3647435ccec1c4737d94c8667f3ad4dd5ada756` |
| `docs/knowledge-base-contract` | [#67](https://github.com/lcswolf/orinoco-ai/pull/67) | `9f7d655a21a6f2ed05aa2fff1053df94f337d058` |
| `docs/self-health-contract` | [#68](https://github.com/lcswolf/orinoco-ai/pull/68) | `da7de85ee6f57633e58506c714b520c6c8c05946` |
| `docs/optimization-baseline-and-schema-v12` | [#69](https://github.com/lcswolf/orinoco-ai/pull/69) | `025e7efd95eafe769d03fbe7a2733636aa91bf1f` |
| `fix/welsh-auto-language-memory-deduplication` | [#71](https://github.com/lcswolf/orinoco-ai/pull/71) | `c5d3fe6ec79caf534be1af85972d493778424bad` |
| `feat/admin-dashboard-entrypoint` | [#72](https://github.com/lcswolf/orinoco-ai/pull/72) | `ece8ce20403e41a0407fd738de7dc4b7e1a8cd45` |
| `fix/current-egg-cookie-secure-setting` | [#73](https://github.com/lcswolf/orinoco-ai/pull/73) | `88ab082eb5b81f12911b3b590d9d2c1b8e87f437` |
| `fix/memory-reference-context-cleanup` | [#74](https://github.com/lcswolf/orinoco-ai/pull/74) | `f27b503d9612ee558d0de153f424bed9f5bdf6dd` |
| `docs/current-fix-acceptance-checklist` | [#75](https://github.com/lcswolf/orinoco-ai/pull/75) | `063437f61e42c73bca87b8c5a3a658ef1b48b767` |
| `feat/self-health-contract` | [#76](https://github.com/lcswolf/orinoco-ai/pull/76) | `e8fa236a3fe42831c869879617c700f4edddf9c0` |
| `feat/admin-performance-monitor` | [#77](https://github.com/lcswolf/orinoco-ai/pull/77) | `1412c38e031cc26ea22834e5b8e8fbf4c764e75d` |
| `docs/post-merge-audit-refresh` | [#78](https://github.com/lcswolf/orinoco-ai/pull/78) | `91e534f32229f3b5e6fa72d08fec9cbc6f053fb4` |
| `docs/staging-image-baseline-correction` | [#79](https://github.com/lcswolf/orinoco-ai/pull/79) | `217491b13e77128ffb011591789dcc1eb267ade8` |
| `docs/refresh-staging-baseline-2026-11-29` | [#80](https://github.com/lcswolf/orinoco-ai/pull/80) | `89a33ca404846b0ac16a4f38932dad3812119d82` |
| `docs/session-cookie-troubleshooting-current-main` | [#87](https://github.com/lcswolf/orinoco-ai/pull/87) | `fd5a33064a07f75c92d3551210a2e1811ba5bb36` |
| `feat/pterodactyl-readonly-resources` | [#90](https://github.com/lcswolf/orinoco-ai/pull/90) | `468079a5a9c05c375f2030651a746884b25f0419` |
| `feat/discord-pterodactyl-readonly-context` | [#91](https://github.com/lcswolf/orinoco-ai/pull/91) | `27f8691b828fc4f13aeca4d20826df0ae148554e` |
| `feat/read-only-rcon-minecraft-rust` | [#93](https://github.com/lcswolf/orinoco-ai/pull/93) | `f9aff8436b2c56cc6b23019fba1f738df9553cea` |
| `feat/progressive-investigation-core` | [#94](https://github.com/lcswolf/orinoco-ai/pull/94) | `2b4af113cc436934cb3813d97e6a3ddce5313ade` |
| `feat/game-server-progressive-status-check` | [#95](https://github.com/lcswolf/orinoco-ai/pull/95) | `cf34467b152bd5bc6fbc46ac305ee5da292b0e0a` |
| `feat/approval-policy-contract-rebased` | [#99](https://github.com/lcswolf/orinoco-ai/pull/99) | `a1ae37c4618ed4db10bdba351296ae4fe4cb7a0c` |
| `feat/minecraft-pterodactyl-adapter-rebased` | [#100](https://github.com/lcswolf/orinoco-ai/pull/100) | `fcf3975b27432fe32f5c232b5cdf11b68883caf0` |
| `fix/first-live-chat-quality` | [#101](https://github.com/lcswolf/orinoco-ai/pull/101) | `83b83088e17b9b693077f8da332bdcca5d61b9c9` |
| `feat/separate-memory-and-settings-pages` | [#102](https://github.com/lcswolf/orinoco-ai/pull/102) | `627bbae09da7881c42064e1b3a9062912eb1d643` |
| `fix/qwen3-empty-final-response` | [#104](https://github.com/lcswolf/orinoco-ai/pull/104) | `7c0317805771156fa842f9ea92349ebbc4ab3b7b` |
| `feat/mutable-stable-beta-image-tags` | [#105](https://github.com/lcswolf/orinoco-ai/pull/105) | `33064459009dc6f602eff708efd7f4aa26dd54be` |
| `feat/admin-download-error-log` | [#106](https://github.com/lcswolf/orinoco-ai/pull/106) | `60a13e6d566f05ec88171b61e31bc64cb1c690d0` |
| `fix/error-log-metadata-only` | [#107](https://github.com/lcswolf/orinoco-ai/pull/107) | `33728ff2cfd24ecf47575a3dd0ebb56049d53986` |
| `fix/prevent-internal-draft-leak` | [#108](https://github.com/lcswolf/orinoco-ai/pull/108) | `7e35480abeb27d4ea55d4c7d00f065d96ad4886b` |
| `docs/update-pterodactyl-model-test-plan` | [#109](https://github.com/lcswolf/orinoco-ai/pull/109) | `fdc569fb205b54ae2ae10f3b9025ae00e3e0876b` |
| `feat/discord-acknowledgements-main-port-v2` | [#110](https://github.com/lcswolf/orinoco-ai/pull/110) | `61d1917c74996f9ffe03d48f0f96b9f7180377f3` |
| `feat/independent-self-health-watchdog` | [#111](https://github.com/lcswolf/orinoco-ai/pull/111) | `83855e1d6eb57805ff1e057501b31b0c8aa04153` |
| `feat/supervised-worker-heartbeats` | [#112](https://github.com/lcswolf/orinoco-ai/pull/112) | `1ceb23395c0bf7d53a3577ce81490d869c3e9fb6` |
| `feat/discord-queue-health` | [#113](https://github.com/lcswolf/orinoco-ai/pull/113) | `b190c9f8b09f590597fb04a4f9ee48c8bbbe8ab6` |
| `perf/reserve-cpu-for-app` | [#114](https://github.com/lcswolf/orinoco-ai/pull/114) | `e768f4247af3b05890ddf935dce372653520cf9c` |
| `perf/warm-model-keepalive` | [#115](https://github.com/lcswolf/orinoco-ai/pull/115) | `77d01c7926bafb1a9ba739cdb75cc1c39afe59a2` |
| `perf/adaptive-cpu-management` | [#116](https://github.com/lcswolf/orinoco-ai/pull/116) | `ccb37f2899f5555521392897666cebac632aec3f` |
| `fix/welsh-language-detection` | [#117](https://github.com/lcswolf/orinoco-ai/pull/117) | `a93be9ff576596a74eab34f707e2f1262f076a6e` |
| `feat/diagnostic-inference-errors` | [#118](https://github.com/lcswolf/orinoco-ai/pull/118) | `9c46e2d70a162f6281f65511b4bae36aed1baf77` |
| `feat/pastebin-diagnostics-publishing` | [#119](https://github.com/lcswolf/orinoco-ai/pull/119) | `5fa834bbdb9d2e5cfca9c968f421687c611340a7` |
| `docs/repository-housekeeping-2026-12-02` | [#120](https://github.com/lcswolf/orinoco-ai/pull/120) | `5b93ffeec368fef4db26dc82e61892e1d647e7d9` |
| `docs/branch-cleanup-candidates-2026-12-02` | [#121](https://github.com/lcswolf/orinoco-ai/pull/121) | `411767e56fff171f82a1a976fccef9fa3bfbb9c7` |
| `docs/finalize-branch-audit-after-pr121-2026-12-02` | [#122](https://github.com/lcswolf/orinoco-ai/pull/122) | `ea71cef4e0aa926e1596b0b248690a2d7951027b` |

## Additional ancestor/duplicate candidates

These two branches were compared directly against `main` and returned **0 commits ahead**; their tips are already ancestors of main. Neither has an open PR head.

| Branch | Tip SHA | Comparison |
|---|---|---|
| `feat/pastebin-diagnostic-sharing` | `a015b1c68f64009ba1fc07871121d39b38bffc4d` | 0 ahead, 5 behind |
| `feat/minecraft-chat-and-manual-ping` | `aeeede6cb79754b11532ed19a6876e2e4a005347` | 0 ahead, 96 behind; same tip as `feat/connect-minecraft-ping-to-chat` |

## Keep

- `main`.
- All six currently open Dependabot PR branches.
- Any branch not listed above. In particular, preserve branches with closed-but-unmerged PRs, branches with commits ahead of main, and branches whose purpose is unclear until their commits have been reviewed.
- PR #119 and PR #117 are now merged; their exact branch tips appear in the merged-PR list above.

## Safe cleanup procedure

1. Open the linked merged PR and confirm it remains merged.
2. Confirm there is no open PR using the branch as its head or base.
3. Delete only the branch ref; do not delete tags, PRs, issues or repository objects manually.
4. Enable **Settings → General → Pull Requests → Automatically delete head branches** to prevent future merged PR branches accumulating.

The current GitHub connector used for this audit does not expose a branch-delete action, so **no branch refs were deleted by this audit**. This document records the exact candidate refs for a manual cleanup pass. Re-run the branch/PR inventory before deleting because branch state can change after this snapshot.
