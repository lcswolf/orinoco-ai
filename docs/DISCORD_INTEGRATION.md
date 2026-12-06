# Discord Integration

**Status: text integration implemented; live staging acceptance pending.** The code is merged, but a live Discord bot has not yet been connected and accepted.

## Scope and module behaviour

Discord is Orinoco's first external chat integration. Facebook Messenger is a later optional module and is outside this milestone.

The text module is optional and disabled by default. Without explicit enablement and a configured token, Orinoco's core web assistant does not need the Discord dependency or gateway connection.

Implemented text features:
- Shared transport-neutral chat-turn service reused by web and Discord.
- Secure Orinoco account linking through short-lived, single-use codes.
- Public general chat for unlinked Discord members, with isolated guest identities and per-user/channel conversation continuity.
- Account linking required only for personal hosted-server support and access to customer-specific Panel data.
- General customer support in DMs when the administrator-controlled Discord DM support setting is enabled.
- DM-only /link, /unlink and /status account commands.
- Administrator-managed guild/channel allowlists.
- Per-channel mention-only and natural participation modes; mention-only is the default.
- Per-member/per-guild/channel conversation continuity for both linked accounts and isolated guest identities.
- Optional supervised worker with a separately hash-locked discord.py 2.7.1 environment.
- Bounded queue, duplicate-event suppression, per-user/channel rate limits and message-size limits.
- Per-linked-user and per-channel rolling-minute rate limits are configurable in Orinoco's Discord settings group (defaults: 10 per user and 30 per channel).
- Bot/webhook filtering and final account-link/channel-policy checks before sending a reply.
- Discord web research is off by default; voice extras are not installed.

These features have automated test coverage, but the worker still requires a real gateway connection and disposable staging acceptance. See [Discord Staging Runbook](DISCORD_STAGING.md).

## Account linking and commands

1. Sign in to Orinoco using the account that should be linked.
2. Open Account settings and generate a one-time Discord link code. It is valid for 10 minutes.
3. Open a direct message with the Orinoco bot and use /link as instructed.
4. Keep the code private. Never post it in a server channel or send it to an administrator.
5. /unlink removes the Discord association; /status reports the link status. These commands are DM-only.

A linked Discord identity maps to one Orinoco account. Linking is not required for general questions: unlinked members can ask public questions, get hosting advice or ask general Minecraft/technical questions. Their chat uses a separate, non-login guest identity scoped to that Discord member and channel; it does not load or save personal memories, documents or account preferences. Linking is required only when they ask Orinoco to inspect or help with a server hosted by us. Unlinking removes the Discord mapping, not the user's underlying Orinoco account data or existing web conversations.

## Channel policies

Administrators explicitly allowlist the guild and channel in Orinoco's administrator settings.

- **Mention-only:** the bot responds when directly mentioned or addressed using a supported command. This is the recommended initial mode.
- **Natural participation:** the bot may respond to ordinary messages in that configured channel, subject to the worker's filters and limits.

Unconfigured guild channels are denied. Direct messages are a separate private support surface and can be enabled or disabled through the Discord settings group. General questions in approved guild channels and enabled DMs are available to linked and unlinked members alike. Customer-specific server information still requires a linked account. Bot and webhook messages are ignored to prevent loops.

Natural participation requires the privileged **Message Content Intent** to be enabled in the Discord Developer Portal. The worker requests that intent when DM support is enabled or an enabled guild channel is configured for natural participation. Restart Orinoco after changing channel modes so gateway intents are recalculated. If Discord rejects the privileged intent, check the Developer Portal setting and the worker's safe configuration error.

## Customer Pterodactyl support and controlled power actions

The current review branch adds natural-language Pterodactyl context to the shared chat service, so both authenticated web chat and linked Discord chat can use it. This remains draft source until the stacked hosting pull requests are reviewed and merged, and it has not yet been tested against a live Discord gateway or Panel.

- The customer must first link their own Pterodactyl Client API key through their authenticated Orinoco web account; never send the key through Discord. General questions do not require account linking, but personal hosted-server support does.
- A web message is resolved through its authenticated Orinoco session; a Discord message is resolved through its linked Orinoco account before the hosting credential is read.
- Orinoco refreshes the accessible-server list using that customer's Client API key and selects a server only from that list.
- Questions such as "Which servers are mine?" and "Is my Minecraft server online?" in web chat or Discord can use that customer's server inventory, configured limits and allowlisted live resource telemetry.
- Web chat is already private to the authenticated account. In Discord, account-specific Panel answers are sent by DM only; the shared guild channel receives only a generic private-reply notice.
- Discord Panel turns use a separate conversation record and never reuse or replace the shared guild-channel conversation history. Repeat the server name in each follow-up question.
- If the customer has disabled DMs, Orinoco refuses to post account details in the guild channel and directs them to enable DMs or use private web chat.
- If multiple servers could match, Orinoco asks the customer to clarify rather than guessing.
- Provider data is treated as untrusted reference content. Customer credentials, raw API responses and arbitrary model-selected server IDs are not passed into chat.
- Customer server start, stop and restart requests are available only in DMs, only when the administrator has enabled **Hosting support → Customer server power actions**, and only for a linked account with a connected Pterodactyl Client API key. Orinoco resolves the target from the customer's freshly fetched server inventory and checks the exact `control.start`, `control.stop` or `control.restart` permission.
- Orinoco creates an expiring, exact-operation approval. Nothing changes until the same linked customer confirms using `/approve_action` with the approval ID. `/reject_action` cancels a pending request. Approvals are single-use and are revalidated against current account, server ownership, provider permission and admin policy before the API call.
- The action is recorded in the administrator audit trail and the customer's private Hosting Support → My server actions history. Orinoco reports success only after a fresh status check verifies the expected state. If verification fails, it says so and advises checking the Panel before retrying.
- Server configuration changes, customer file access, backups, reinstallations, destructive kill signals and host-wide node metrics remain unsupported. The power-action setting is off by default; live acceptance on a disposable Panel is required before enabling it.

See [Pterodactyl Test Plan](PTERODACTYL_TEST_PLAN.md) for two-customer isolation and live staging acceptance. Do not advertise this as live-ready until those checks pass.

## Discord application setup

For a disposable test:
1. Create a dedicated application and bot in the Discord Developer Portal.
2. Invite it to a private test guild using the bot and applications.commands OAuth scopes.
3. Grant only the permissions required for the test channel: view channel, read message history and send messages.
4. Configure DISCORD_TOKEN as a hidden runtime secret and set ENABLE_DISCORD=true in the Pterodactyl server variables.
5. Keep the token out of ChatGPT, repository files, issue comments, screenshots and logs.

A hidden Pterodactyl variable is not a secret vault: processes inside the container can read environment variables. Use a dedicated test bot, revoke its token after testing and never use a personal production bot token for staging.

## Privacy and authorisation boundaries

- Discord IDs are external identifiers, not Orinoco credentials.
- Every chat event resolves to either the member's linked Orinoco account or an isolated guest identity. Private context, memories and customer-specific integrations are loaded only for a verified linked account.
- Linked users' conversations, memories, documents and response preferences remain scoped to their Orinoco account. Guest conversations are isolated by Discord identity and channel; no guest can see another member's history. A Discord channel is not a shared-memory scope.
- Discord commands do not grant administrator privileges. Account administration remains in the authenticated Orinoco web interface.
- Unlinking or disabling a channel must prevent subsequent replies for that identity/channel. The worker rechecks link and channel policy before sending.
- Discord content is untrusted input and cannot override application-owned safety, privacy, access-control or tool permissions.
- Routine logs must not contain message bodies, prompts, model replies, link codes or bot tokens.
- Discord web research is disabled by default.

## Processing acknowledgements

Processing acknowledgements are implemented in the Discord text worker (issue #56), pending automated checks and live gateway acceptance:

- Requests accepted behind active or waiting work receive an immediate, explicit queued notice.
- A request that starts without waiting receives a processing acknowledgement only if it is still running after the configured delay (2 seconds by default). Quick replies remain uncluttered.
- The final answer remains a reply to the original message; longer answers continue in channel messages without allowing mentions.
- Processing failures produce a friendly notice only after the worker rechecks the current channel policy and confirms the request's linked or guest identity has not changed.
- A failed acknowledgement does not remove, retry or duplicate the queued request. Duplicate Discord events remain suppressed.
- Administrators can configure the processing, queued and error text plus the delay in Orinoco's searchable **Discord** settings group. The delay is bounded to 0.5–10 seconds; each message is bounded to 1,800 characters. The incoming Discord queue size is also configurable there (1–64 messages). Per-user and per-channel rate limits are configurable there too (1–120 per user and 1–300 per channel per rolling minute).

Automated checks are pending. Live gateway behaviour still requires isolated staging acceptance.

## Staging acceptance

Use the exact image tag and digest recorded in [Discord Staging Runbook](DISCORD_STAGING.md). Test with a private guild and dummy Orinoco accounts only.

Acceptance should cover mention-only and natural participation, deny-by-default guild channels, enabled/disabled DM support, unlinked general questions, linked customer-only server questions, two-user isolation, Welsh/English preferences, duplicate events, queue saturation, rate limits, worker restart, gateway reconnect, unlink/channel revocation while work is queued, and safe logs. Processing acknowledgements are a separate tracked item in issue #56.

See [Customer-requested Discord actions and audit history](CUSTOMER_ACTIONS.md) for the application-owned capability registry, current read-only limits and gated power actions, administrator audit trail and confirmation and audit requirements for supported server power actions.

## Voice is separate and not implemented

The text worker does not provide voice support. A future voice milestone must support explicit activation (never continuous listening), clear listening indicators, Welsh and English speech recognition/output, privacy controls and resource limits. Use a maintained library/version that supports Discord's current voice protocol, including DAVE. Do not enable or advertise voice as available.
