# Game-server update strategy registry

## Status

The first implementation is a read-only, fail-closed strategy contract in
`orinoco.game_servers.update_strategy`. It does not execute updates, call the
Game Panel, read customer files, or publish strategies to customers. The
registry is currently empty: no automated game-server update is enabled.

## Matching requirements

A strategy can be considered only when all of the following are known:

- The workload assessment is identified, not unknown or ambiguous.
- The server software is explicitly verified.
- The installed game version is verified; a live protocol version or startup
  log hint in `reported_version` is not sufficient.
- The installation method is independently established. It must not be
  inferred from a game name, Egg display name or Docker image.
- The strategy matches the exact workload, software and installation method.
- For any Game Panel Egg installation, the selected Egg UUID supplied to the
  resolver must be corroborated by exactly one distinct value in the workload
  evidence from the authenticated Game Panel Egg metadata source. Missing,
  conflicting or mismatched UUID evidence is unverified and cannot match.
- If the strategy is Egg-specific, that authenticated UUID must match exactly.

Multiple matching strategies are ambiguous and are not selected.

## Administrator safety gates

A strategy is unusable unless it is enabled and reviewed, and all of its
preservation, backup and rollback verification gates are true. Strategies that
require a server-software build must also have a verified installed build.
Pterodactyl reinstall strategies must always be bound to an exact Egg UUID.

The source URL is an HTTPS reference only. The registry never fetches or
executes it. Egg install scripts, downloaded software, commands and workflows
are never run as part of strategy selection.

## Strategy types

The contract currently names four possible strategy kinds:

- `egg_reinstall`
- `manual_file_replacement`
- `version_pinned_installer`
- `in_place_updater`

Naming a kind does not implement its execution mechanism. No strategy can
execute from this module; it returns only a typed match or a reason why no
strategy can be offered. Execution requires a separate, future approval,
backup, idempotency, audit and post-update verification workflow.

## Privacy and isolation

The resolver accepts a previously built, customer-scoped workload assessment
and explicit installation metadata. The caller-provided Egg UUID is not trusted
on its own: for Egg installations it must match the unique UUID fact sourced
from authenticated Game Panel Egg metadata in the assessment. The resolver
does not accept customer IDs, hostnames, credentials, paths, raw server files
or model-generated commands. The caller remains responsible for obtaining all
evidence through authorised, read-only provider adapters.
