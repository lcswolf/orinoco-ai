# Legacy test VPS runbook — superseded

**Do not use this runbook for the current Orinoco staging test.** It describes an earlier proposal to temporarily stop the game server on an existing 2 vCPU / 2 GiB VPS. That is no longer the selected test arrangement.

The existing game-server VPS and its workloads must remain untouched. The current plan is to use a separate disposable London Linode Shared CPU 8 GB host, with Orinoco isolated in its own Pterodactyl server. The Linode has not yet been provisioned.

Use these current documents instead:

- [Discord Staging Runbook](DISCORD_STAGING.md) — current image, disposable host plan, app-only smoke test and Discord acceptance.
- [Pterodactyl Test Plan](PTERODACTYL_TEST_PLAN.md) — detailed Panel/Wings and Egg verification.
- [Pterodactyl Egg](PTERODACTYL_EGG.md) — Egg configuration and runtime notes.
- [Project Status](PROJECT_STATUS.md) — verified implementation and outstanding release gates.

Do not stop, reconfigure, reinstall or otherwise modify the existing game server as part of the current staging plan. Any future test on that host would require a separate explicit decision and its own risk review.
