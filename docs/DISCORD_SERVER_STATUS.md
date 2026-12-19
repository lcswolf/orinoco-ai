# Discord server status posts

**Status: implementation in draft PR #365; disabled by default and not yet staging-tested.**

## Goal

Let a customer configure a channel in their own Discord guild where Orinoco maintains a single status message for the game server(s) they have explicitly linked and authorised. Support chat and status publishing are separate concerns: a status refresh must never enter the LLM conversation queue.

## Agreed defaults

- Five minutes (300 seconds) is the normal refresh target.
- One existing Discord message is edited in place; routine refreshes do not create new messages.
- The message includes the current status, supported game-specific statistics, and the time of the last successful check.
- Old observations are visibly marked stale. A timeout or failed query is inconclusive, not proof that a server is offline.
- Customer support work has priority over status refreshes.
- The feature is optional and operator-disabled by default until the complete workflow is ready.

## Multi-guild isolation

Persist a status configuration keyed by Discord guild and status channel, with the Discord message ID, linked Orinoco customer ID, Pterodactyl server identifier, enabled state, and scheduling/freshness metadata. Enforce uniqueness and ownership in the database, not only in Discord command handlers.

A guild administrator may select the status channel, but that alone does not grant access to a game server. The linked customer must invoke `/status_post` with the exact server identifier from their authenticated Game Panel inventory; that explicit command is the customer's consent to publish minimal process status to the current guild and channel. Revalidate account activity, current Panel origin, credential, accessible server inventory, guild membership, and the stored guild/channel/message relationship before each refresh. Unlinking an account, losing server access, disabling the configuration, or removing the bot must stop future updates.

Never publish credentials, allocation IPs, internal addresses, raw provider payloads, or data belonging to another customer. Only normalized, allow-listed fields are eligible for the status embed.

## Polling and workload adaptation

Use one durable, globally bounded scheduler/lease queue. Do not create one timer or polling task per guild. Stagger due times across guilds and servers; enforce a configurable global concurrency ceiling and customer fairness.

The new pure policy in `orinoco/discord/status_scheduler.py` establishes:
- Normal target: 300 seconds.
- Moderate pressure: 480 seconds.
- High pressure: 600 seconds.
- Critical resource pressure or repeated provider failures: 900 seconds.
- Respect Discord `Retry-After`, bounded to one hour.
- Require three stable observations before returning to the five-minute target.

The scheduler integration must measure effective cgroup CPU and memory pressure, Discord support queue depth/age, provider latency/failures, and Discord rate-limit responses. When critical pressure occurs, status work is the first workload deferred; it must not consume support-worker capacity. Record the reason for deferral with low-cardinality structured events, without customer identifiers or secrets.

The status publisher reuses the existing shared `hosting_monitoring_capacity_leases` budget and provider back-off state without changing the existing customer-opted-in monitoring feature's 10-minute minimum. Status subscriptions use their own durable due-time and lease records, with a global concurrency cap and per-customer fairness.

## Status data and rendering

Use the existing approved read-only game protocol adapters and Pterodactyl resource API. Do not create a second arbitrary network-query path. Each game adapter declares which fields are genuinely available; omit unsupported fields rather than infer them. Remote-controlled strings must be bounded and sanitised before Discord rendering.

Suggested common fields:
- Online / offline / unknown (with inconclusive distinct from offline).
- Player count and capacity, only where the protocol provides them.
- Game/version or map only where trusted evidence supports it.
- Last successful check and freshness.
- A short explanation when stale, rate-limited, or temporarily unavailable.

Use Discord embeds with bounded text and safe mention settings (no accidental @everyone or role pings). On permission loss or a deleted message, disable or flag the configuration and notify the configuring administrator privately where possible; do not repeatedly create replacement messages without consent.

## Delivery phases

1. **Implemented in draft PR #365:** schema v30 persistence, guild/customer/server isolation, durable leases, shared capacity reservations, opt-out and unlink handling.
2. **Implemented in draft PR #365:** publisher, one-message edit/update, safe mentions, stale/inconclusive state, private stop notifications, adaptive cadence and a disabled-by-default worker feature flag.
3. **Automated validation:** fake Panel/Discord tests cover publisher refresh, access loss, membership, stale leases, rate limits, message deletion and safe rendering. Additional command/worker lifecycle acceptance coverage is still required.
4. **Staging:** not yet performed. Verify with a dedicated staging guild and disposable server only after all checks and review pass.
5. **Rollout:** feature flag remains off by default. No production guild or customer server is enabled by this PR.

No production guild, customer game server, beta release, deployment, or merge is part of this development slice.


## Operator setting and commands

The administrator setting `discord.status_posts_enabled` maps to `ORINOCO_DISCORD_STATUS_POSTS_ENABLED` and defaults to `false`. It is independent of the existing Discord integration and hosting-support module switches. Keep it disabled until the staging acceptance run is complete.

- `/status_post server_identifier`: guild-only; the linked customer explicitly opts in to one status message in the current text channel.
- `/status_post_off server_identifier`: stops only the invoking customer's matching status post in the current guild and channel.

The publisher edits the stored message only. It does not create replacement messages during routine refreshes and does not invoke the LLM queue. It reports the Game Panel process state, not external game connectivity.
