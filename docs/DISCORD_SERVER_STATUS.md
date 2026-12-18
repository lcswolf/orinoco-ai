# Discord server status posts

**Status: opt-in setup/stop commands, durable guild-scoped leases and a single-message publisher are implemented behind an operator-disabled feature flag. Full protocol integration, fake-provider acceptance tests and staging acceptance remain outstanding.**

## Goal

Let a customer publish a status message in a Discord guild for a game server they have explicitly linked and authorised. Status refreshes run in a dedicated supervised task and never enter the LLM conversation queue.

## Agreed defaults

- Five minutes (300 seconds) is the normal refresh target.
- One existing Discord message is edited in place; routine refreshes never create replacement messages.
- The current implementation publishes the Game Panel's normalised running/stopped process state. It does not claim that the game protocol is reachable. Game-specific player counts, map and protocol versions are omitted until their approved adapters are integrated.
- The message shows the last confirmed Game Panel process state and check time. When a later check is inconclusive, the last confirmed process state is visibly marked stale; an API timeout is never treated as stopped. A running container is not proof that the game protocol is reachable.
- Customer support work has priority. Status work is deferred during critical CPU/memory pressure or a severely aged support queue.
- The feature is optional and operator-disabled by default.

## Multi-guild isolation and consent

A customer runs `/status_post` in the text channel where they want the message. The command requires a linked customer account, revalidates the exact linked Panel account and server inventory, checks that the bot can view/send/read message history in that channel, and asks the customer to explicitly opt in by creating the post. `/status_post_off` revokes only that customer's post in the current channel.

The database record is scoped to one Discord guild, channel, linked Discord customer, exact Panel account and server identifier. A channel selection does not grant access to a server: the server must be present in the customer's currently authenticated Panel inventory. The worker revalidates the Discord-to-Orinoco link, Panel account, current Panel origin, credential and exact server inventory before every refresh.

Unlinking a Discord identity cascades its status records. Unlinking the relevant Panel account disables its posts and clears leases. Losing server access or Panel authentication also disables the post and privately notifies the customer. If the channel/message is deleted or the bot loses permission to edit it, the post is disabled and the customer is privately notified. Routine refreshes never create a replacement message.

Never publish credentials, allocation IPs, internal addresses, raw provider payloads, or data belonging to another customer. Server names are bounded, control characters and mentions are neutralised, and all bot messages use disabled mention parsing.

## Polling and workload adaptation

Use one durable global claim/lease queue, not a timer or polling task per guild. Initial due times are deterministically staggered. Claims are globally bounded, allow at most one active lease per customer, and require an existing message target and active linked accounts. Initial `/status_post` inventory and resource checks reserve the existing on-demand Panel capacity lease. Each scheduled status claim also reserves the existing `hosting_monitoring_capacity_leases` budget, so setup, status posts, scheduled customer monitoring and on-demand Panel refreshes share the same global Panel API concurrency limit. Completion, opt-out, unlink and automatic revocation release both leases. Status claims also honour the shared Panel provider `Retry-After` state; a Panel rate limit updates that shared backoff so other monitoring jobs pause as well. Lease tokens expire; completion is accepted only while the exact status and shared capacity leases are still current.

The pure policy in `orinoco/discord/status_scheduler.py` establishes:
- Normal target: 300 seconds.
- Moderate pressure: 480 seconds.
- High pressure: 600 seconds.
- Critical resource pressure or repeated provider failures: 900 seconds.
- Respect Discord/provider `Retry-After`, bounded to one hour.
- Require three stable observations before returning to the five-minute target.

The worker samples effective CPU load, cgroup memory pressure, Discord support queue depth/age and active processing time. High/critical CPU or memory pressure, a deep/aged support queue, or prolonged support processing defers status work before claiming due items. The selected cadence also accounts for queue pressure, provider latency/failures and provider/Discord Retry-After values. Low-cardinality events and a dedicated heartbeat expose cadence/defer reasons without customer identifiers or secrets.

The existing customer-opted-in `hosting_monitoring_worker` remains separate, including its 10-minute minimum and its own lease/capacity semantics. Discord status posts do not alter that worker or its cadence.

## Persistence boundary

The dedicated `discord_server_status_subscriptions` table is separate from `hosting_monitoring_subscriptions`. It stores only guild/channel/customer/Panel-account/server ownership, message ID, consent state, base/effective intervals, due/freshness timestamps, last confirmed state, bounded failure counters and expiring lease metadata. No Panel token, allocation address or raw provider response is stored.

Database opt-in checks the active Orinoco account, Discord-to-Orinoco link and exact linked Panel account. The command additionally revalidates the selected server against the authenticated Panel inventory before creating the message. Opt-out clears the lease immediately. Re-enabling resets stale observations while retaining the existing message ID.

The supervised Discord worker claims due records in a single loop, revalidates ownership and server inventory, and edits only the stored message. Automatic revocation is conditional on the exact unexpired worker lease, so an older refresh cannot disable a subscription that the customer has since re-enabled. Successful online/offline observations update last-success state and timestamp. Failed checks are stored as inconclusive, retain the last successful state, and increase the adaptive interval. A deleted target or lost permissions disables the record rather than repeatedly trying to create new messages.

The `discord.status_posts_enabled` feature flag defaults to false. Setup and stop commands remain available only when Discord, hosting support and the status-post feature are enabled; opt-out remains possible through the command while the worker is stopped.

## Remaining work before rollout

- Integrate approved Minecraft Java/Bedrock protocol adapters so supported player counts/capacity can be shown; add other games only through their approved adapters.
- Consider a bounded embed presentation after protocol fields and sanitisation are covered by tests. Current messages are deliberately plain text.
- Add full fake Discord/Panel integration tests for multi-guild isolation, permissions, queue pressure, rate limits, deleted messages/channels, shutdown and customer unlink.
- Run acceptance against a dedicated staging guild and disposable server only after automated checks pass.

No production guild, customer game server, beta release or deployment has been used. This issue explicitly requires separate approval before merge.
