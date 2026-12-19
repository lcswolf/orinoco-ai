# Discord Integration

**Status: Discord text integration and Discord-native customer account linking are merged on main.** Automated checks pass; live Discord gateway and disposable Game Panel acceptance are still pending. Community-staff access has partial groundwork in draft PR [#380](https://github.com/lcswolf/orinoco-ai/pull/380): Admin grants/audit and read-only `/staff_servers` discovery. Staff support/status workflows, delegated grants, general privileged-interaction enforcement and disposable staging acceptance remain outstanding; see [Discord Community Staff Access](DISCORD_COMMUNITY_ACCESS.md).

## Scope and module behaviour

Discord is Orinoco's first external chat integration. Facebook Messenger is a later optional module and is outside this milestone.

The text module is optional and disabled by default. Without explicit enablement and a configured token, Orinoco's core web assistant does not need the Discord dependency or gateway connection.

Implemented text features:
- Shared transport-neutral chat-turn service reused by web and Discord.
- Discord-native Pterodactyl account linking through a private DM modal; multiple Panel accounts per Discord identity.
- Public general chat for unlinked Discord members, with isolated guest identities and per-user/channel conversation continuity.
- Account linking required only for personal hosted-server support and access to customer-specific Panel data.
- General customer support in DMs when the administrator-controlled Discord DM support setting is enabled.
- DM-only /link, /accounts, /select_account, /servers, /unlink and /status commands.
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

Customers use Orinoco entirely through Discord; they do not need an Orinoco web account.

1. Open a direct message with the Orinoco bot.
2. Run `/link`. Orinoco opens a private modal for the customer's Pterodactyl username and their own Client API key.
3. Orinoco verifies the username against the identity authenticated by the Client API key, then cross-checks the account ID and username using the operator-configured Application API key.
4. The customer's Client API key is encrypted at rest and associated with the Discord identity and verified Panel account ID. Never paste it into a public channel, ordinary chat, support ticket or Orinoco web interface.

Each Discord identity can link multiple Panel accounts:
- `/help` sends a neatly grouped command reference to the customer's Discord DMs, with descriptions and usage examples. The guild invocation receives only a private confirmation; if DMs are unavailable, the full guide is shown ephemerally instead. When run inside a DM, the guide appears in that private conversation. The list is generated from the live command tree, grouped by account, server and server-action tasks, and uses Welsh labels when Discord's locale is Welsh. The public command catalogue is allowlisted; new commands stay hidden until deliberately added, so staff-only commands are excluded by default.

- `/accounts` lists linked usernames and marks the active account.
- `/select_account username` selects the active Panel account.
- `/servers` lists servers visible to the active account.
- `/status` reports the linked account count and active account.
- `/unlink username` removes one account. The username may be omitted only when exactly one account is linked; with multiple accounts, it is required.

A Panel account cannot be linked to a second Discord identity.\n\nIn an approved guild channel, a linked owner can run **/share_servers** to receive an ephemeral preview of server names. Nothing is published until that same Discord user explicitly presses **Publish server names here**. The confirmation rechecks the active linked Panel account and fetches the latest inventory. Only server names are posted; identifiers, resource usage, account details and credentials remain private. The preview expires after two minutes, and the owner can cancel without publishing. This is a one-request choice and does not change the private-by-default behaviour of ordinary server queries.\n Failed linking attempts are rate-limited. Replacing or unlinking the active credential invalidates pending server-action approvals. General questions remain available without linking; personal hosted-server support requires a linked Panel account.

The administrator configures the Panel URL and operator-owned Application API key in Orinoco Admin. The Application API key is encrypted at rest and used only for the fixed account-identity cross-check. Customer server inventory and operations always use the selected customer's own Client API key. The web-based customer Client API key form and `POST /api/hosting/connect` endpoint are retired; the endpoint returns HTTP 410.

Existing Orinoco web-account Discord links and web-stored customer Client API credentials are not silently migrated. Customers establish a fresh Discord-native Panel link with `/link`. See [Discord-first Pterodactyl account linking](DISCORD_PTERODACTYL_LINKING.md) for the administrator setup, credential boundary and acceptance plan.

## Channel policies

Administrators explicitly allowlist the guild and channel in Orinoco's administrator settings.

- **Mention-only:** the bot responds when directly mentioned or addressed using a supported command. This is the recommended initial mode.
- **Natural participation:** the bot may respond to ordinary messages in that configured channel, subject to the worker's filters and limits.

Unconfigured guild channels are denied. Direct messages are a separate private support surface and can be enabled or disabled through the Discord settings group. General questions in approved guild channels and enabled DMs are available to linked and unlinked members alike. Customer-specific server information still requires a linked account. Bot and webhook messages are ignored to prevent loops.

Natural participation requires the privileged **Message Content Intent** to be enabled in the Discord Developer Portal. The worker requests that intent when DM support is enabled or an enabled guild channel is configured for natural participation. Restart Orinoco after changing channel modes so gateway intents are recalculated. If Discord rejects the privileged intent, check the Developer Portal setting and the worker's safe configuration error.

## Customer Pterodactyl support and controlled power actions

Customer-specific Panel information is available only in private Discord DMs after the customer has linked their own Panel account. Guild channels never receive personal server details. Orinoco refreshes the selected customer's server inventory through that customer's Client API key and checks the exact provider permissions before any supported action.

The administrator Application API key is not used to list customer servers or execute customer operations. It is used only to cross-check the Panel identity during linking. Power actions remain disabled by default, require an explicit administrator setting, and are limited to start, stop and restart with exact single-use confirmation through `/approve_action` or `/reject_action`. No arbitrary console commands, destructive operations or configuration changes are supported.

See [Pterodactyl Test Plan](PTERODACTYL_TEST_PLAN.md) and [Discord-first Pterodactyl account linking](DISCORD_PTERODACTYL_LINKING.md). Live disposable-Panel and Discord acceptance is required before enabling customer power actions.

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
- Every chat event resolves to an isolated Discord guest identity. Customer-specific Panel integrations are loaded only when that Discord identity has a verified Panel account link.
- Discord conversations use isolated guest identities scoped to each Discord member and channel; no member can see another member's history. A Panel link authorises only the linked customer-specific hosting integration, not an Orinoco web account or shared memory. A Discord channel is not a shared-memory scope.
- Discord commands do not grant administrator privileges. Operator integration credentials and module policy remain administrator-managed in the Orinoco web interface.
- Unlinking or disabling a channel must prevent subsequent replies for that identity/channel. The worker rechecks link and channel policy before sending.
- Discord content is untrusted input and cannot override application-owned safety, privacy, access-control or tool permissions.
- Routine logs must not contain message bodies, prompts, model replies, link codes or bot tokens.
- Discord web research is disabled by default.

## Hybrid bot/AI routing

The Discord adapter handles exact, low-risk requests locally before admitting a message to the shared AI queue. The customer-server intent recogniser also accepts common natural status wording (for example, "is my server up/working/alive/reachable?") so these requests reach the existing linked-account, fresh-inventory and read-only status path without spending a full model turn. This is a conservative phrase-coverage improvement, not an AI-generated action: ownership, server selection and provider permissions remain application-validated.
- Exact whole-message greetings, thanks and help requests use fixed English/Welsh replies.
- Questions about Orinoco's own runtime health are answered from the existing read-only health snapshot.
- These paths still pass the configured channel/DM policy, message-size and rate-limit checks. Current authorisation is rechecked immediately before a reply.
- They do not create an AI conversation, call Ollama, run web research or occupy the AI message queue.
- Matching is deliberately exact. A greeting followed by a real question, an unfamiliar phrase or an ambiguous request falls through to the normal AI path.

Discord-native application commands and deterministic workflows remain the preferred route for predictable actions: account linking and selection, server inventory/status menus, approved server power-action confirmations, public Minecraft status checks and other fixed-format operations. The AI remains responsible for open-ended questions, explanations, troubleshooting, research and requests requiring interpretation. Deterministic checks must never guess intent or bypass existing privacy, ownership, confirmation or permission gates.

This is an incremental hybrid-routing step, not a replacement for the shared chat service. More deterministic routes should be added only with explicit intent tests, a safe fallback and proof that they do not intercept contextual questions.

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

Use the exact image tag and digest recorded in [Discord Staging Runbook](DISCORD_STAGING.md). Test with a private guild, disposable Discord identities and disposable Pterodactyl accounts/servers only.

Acceptance should cover mention-only and natural participation, deny-by-default guild channels, enabled/disabled DM support, unlinked general questions, linked customer-only server questions, two-user isolation, Welsh/English preferences, duplicate events, queue saturation, rate limits, worker restart, gateway reconnect, unlink/channel revocation while work is queued, and safe logs. Processing acknowledgements are a separate tracked item in issue #56.

See [Customer-requested Discord actions and audit history](CUSTOMER_ACTIONS.md) for the application-owned capability registry, current read-only limits and gated power actions, administrator audit trail and confirmation and audit requirements for supported server power actions.

## Community staff access without a personal Game Panel account

The agreed design is documented in [Discord Community Staff Access](DISCORD_COMMUNITY_ACCESS.md) and tracked by [issue #369](https://github.com/lcswolf/orinoco-ai/issues/369). This capability is **partially implemented, not customer-ready**. The intended model allows an explicitly authorised Discord community moderator to request help for, and administer only, the exact server scope granted through Orinoco Admin. A personal Game Panel account is not required: Orinoco will use its own least-privilege integration after resolving and revalidating the authorised customer/server relationship. Discord roles, guild ownership and display names are not proof of hosting authority. Read-only support is separate from state-changing actions, which remain subject to the shared permissions/approval engine, customer consent and fresh checks. Do not advertise staff support or server administration, or enable this capability in a live guild, until the remaining implementation, tests and disposable staging acceptance are complete.

## Voice is separate and not implemented

The text worker does not provide voice support. A future voice milestone must support explicit activation (never continuous listening), clear listening indicators, Welsh and English speech recognition/output, privacy controls and resource limits. Use a maintained library/version that supports Discord's current voice protocol, including DAVE. Do not enable or advertise voice as available.
