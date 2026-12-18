# Discord server status posts

**Status: opt-in setup/stop commands, durable leases and a single-message publisher are implemented behind an operator-disabled feature flag; staging acceptance is still outstanding.**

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

A guild administrator may select the status channel, but that alone does not grant access to a game server. The linked customer must explicitly select a server from their authenticated Pterodactyl inventory and confirm that its minimal status information may be published to that guild. Revalidate account activity, current Panel origin, credential, accessible server inventory, guild configuration, and bot channel permissions before each publication. Unlinking an account, losing server access, disabling the configuration, or removing the bot must stop future updates.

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

The existing `hosting_monitoring_worker` already has durable leases, customer fairness, provider back-off and resource-aware scheduling. Before integrating, assess how to extend/reuse those primitives for guild status work without changing the semantics of the existing customer-opted-in Pterodactyl monitoring feature. Its current 10-minute minimum is not the Discord status cadence and must not be silently changed.

## Persistence boundary

The first persistence slice uses a dedicated `discord_server_status_subscriptions`
table. It is deliberately separate from `hosting_monitoring_subscriptions`:
the latter remains the customer-consented Panel resource monitor with its own
10-minute minimum and scheduler semantics.

Each status-post record is scoped to one Discord guild, channel, linked Discord
customer, exact linked Panel account and server identifier. It stores only the
message ID, consent/enabled state, due/freshness fields, adaptive interval,
bounded failure counters and a future worker lease. No Panel token, allocation
address or raw provider response is stored in this table.

Database opt-in checks the active Orinoco account, the Discord-to-Orinoco link
and the exact linked Panel account. The command/publisher must additionally
revalidate the selected server against the authenticated Panel inventory before
calling the persistence helper. Opt-out clears the lease immediately; unlinking
the Discord identity cascades its records, and unlinking the relevant Panel
account disables its status posts.

The persistence layer now includes durable due-item claiming and lease
completion. A supervised Discord worker task claims at most one due status post
per cycle, revalidates the linked customer, Panel account and exact server
inventory, then edits only the stored message. It never creates replacement
messages during routine refreshes. Claims are globally bounded, allow at most one active lease per
customer, require an existing message target and active linked accounts, and
use expiring random lease tokens. A completion is accepted only while its exact
lease remains current; successful online/offline observations update freshness,
while failed queries are stored as inconclusive rather than offline.

The feature flag `discord.status_posts_enabled` defaults to false. Customers
must explicitly run `/status_post` in a standard text channel using a server
identifier from their private `/servers` list; `/status_post_off` revokes their
own post in that channel. Setup verifies the exact linked account and server,
checks the bot's channel permissions, and rolls back partial setup. The worker
rechecks ownership and inventory before every refresh and treats failed provider
checks as inconclusive rather than offline.

Remaining work before rollout: pressure-aware deferral using live resource and
support-queue measurements, stale-message/permission-loss handling, full fake
Discord/Panel integration coverage, and staging acceptance in a dedicated test
guild with a disposable server. No production guild or customer server has been
used.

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

1. **Foundation (current):** pure adaptive cadence policy and unit tests.
2. **Persistence:** guild-scoped configuration, durable leases, fairness, ownership and opt-out tests.
3. **Setup UX:** guild-only setup/disable commands with permission checks and explicit customer/server consent.
4. **Publisher:** one-message edit/update, sanitised embeds, freshness and failure states.
5. **Integration tests:** fake Discord and Panel providers only; test multiple guilds, tenant isolation, queue pressure, retries, deleted channels/messages, permissions and shutdown.
6. **Rollout:** feature flag off by default; test against a dedicated staging guild and disposable server only after automated checks pass.

No production guild, customer game server, beta release, deployment, or merge is part of this development slice.
