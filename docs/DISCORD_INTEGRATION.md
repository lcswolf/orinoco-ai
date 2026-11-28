# Discord Integration Design

**Status: planned; text integration is the first implementation target.** This document records the security and product boundaries for the first Discord module. It is not evidence that a Discord bot is implemented or connected.

## Product scope and priority

Discord is the first external chat integration for Orinoco. Facebook Messenger is a later optional module and is deliberately out of the current implementation scope.

Implementation is staged:

1. Discord text adapter, secure account linking, per-channel response policy and tests.
2. Operational controls, reconnect behaviour, diagnostics and staging acceptance.
3. Voice only after text is stable. Voice listening must begin only after an explicit activation action; automatic always-on listening is not permitted.

The module must be optional and disabled by default. An installation without Discord configured must not need Discord dependencies, credentials, network access or extra background processes to use the core assistant.

## User experience

- A user links their existing Orinoco account to their Discord identity through a short-lived, single-use linking code generated while authenticated to Orinoco.
- The bot confirms successful linking privately. It must never ask for an Orinoco password in Discord.
- Unlinked Discord identities cannot access Orinoco chat, memories, documents or account data.
- A linked Discord identity maps to exactly one Orinoco account unless a future, explicitly designed multi-identity feature is added.
- Administrators can enable or disable the integration and configure permitted guilds/channels.
- Each enabled channel has one of two text response modes:
  - **Mention only:** respond only when the bot is explicitly mentioned or addressed through a supported command.
  - **Natural participation:** respond to ordinary messages in that configured channel, subject to rate limits and anti-loop safeguards.
- The default is mention-only. Unconfigured channels and direct messages are ignored unless an administrator explicitly enables them.
- Bot messages and webhook messages are ignored to prevent loops.
- Replies identify Orinoco naturally and respect the linked account's Welsh/English preference, persona and response preferences.

## Privacy and authorisation

- Discord user IDs, guild IDs, channel IDs and message IDs are external identifiers, not Orinoco account credentials.
- Every inbound message must resolve a verified Discord-user-to-Orinoco-user association before any private context is loaded.
- All chat history, memories and document retrieval remain scoped to the linked Orinoco account. A channel must never become a shared-memory scope by accident.
- Do not expose private web UI session cookies, passwords, bootstrap/recovery tokens, API keys or administrator secrets to Discord.
- Discord commands must not grant administrator privileges. Account administration remains in the authenticated Orinoco web interface.
- Unlinking an identity or disabling the module must revoke further access immediately. Existing Orinoco conversations and memories remain owned by the Orinoco account and are not deleted automatically.
- Log only the minimum operational metadata needed for diagnosis. Do not log message content, prompts, model replies, linking codes or bot tokens in routine logs.
- Apply per-user and per-channel rate limits, message length bounds, bounded inference admission and duplicate-event handling before calling the local model.
- Discord-provided content is untrusted input. It must not override system instructions or authorise tools, account changes or access to another user's data.

## Runtime and configuration

The first implementation should use a maintained Discord library behind a narrow adapter interface. Keep Discord-specific event handling separate from the core chat service so future adapters do not duplicate inference, memory, persona or document logic.

- Store the bot token only as a secret runtime setting; never commit it or expose it through ordinary user settings.
- Keep the module disabled unless a valid token and explicit administrator enablement are present.
- Use a supervised, restartable worker or an equivalently isolated lifecycle. A Discord gateway disconnect must not take down the web application or local model service.
- Do not expose the Discord gateway or Ollama port publicly. The worker makes outbound connections only.
- Persist account links and channel policies in Orinoco's database with migrations and ownership checks.
- Keep ordinary users' UI simple. Discord credentials, guild/channel allowlists, response policy and diagnostics are administrator-only.
- Avoid making the Discord library a mandatory dependency for installations where the module is disabled; use an optional dependency group or a separately installed worker extra.

## Core chat boundary

The existing authenticated web chat route contains request/session-specific handling as well as model orchestration. Before Discord can safely reuse chat, extract a transport-neutral chat service that accepts an already-authorised Orinoco user, bounded message text and an explicit conversation context. The service must reuse the existing account-scoped memory, preference, persona, document and local-model logic.

The web route and Discord adapter must both call this shared service. The Discord adapter must not call the HTTP route internally, forge a browser session, or duplicate prompt construction.

The shared service must preserve the existing generation lock/admission controls and per-account rate limits. Transport-specific limits must be applied before work is admitted.

## First implementation milestones

1. **Core seam:** extract and test a transport-neutral chat operation without changing web-chat behaviour.
2. **Identity linking:** add expiring, single-use, hashed linking tokens and a unique Discord identity association; test replay, expiry, revocation and account isolation.
3. **Channel policy:** persist administrator-controlled guild/channel allowlists and mention-only/natural participation modes; default to deny.
4. **Text worker:** implement event filtering, deduplication, bounded messages, rate limits, safe replies and graceful reconnect.
5. **Operations:** add disabled-by-default configuration, token handling, worker health/diagnostics and admin controls.
6. **Acceptance:** test two separate Orinoco users in the same and different Discord channels, unlinking, disabled mode, reconnects, Welsh/English replies and abuse limits on a disposable staging instance.

No live Discord bot should be connected until the user supplies/authorises a bot token and the module has passed the staging acceptance tests. Voice is out of scope for the first text release.


## Optional text-worker dependency

The Discord text worker uses the separately hash-locked `discord.py 2.7.1` dependency from [PyPI](https://pypi.org/project/discord.py/). It is intentionally kept out of the core runtime requirements and does not include the library's voice extra. The optional worker environment is installed only when Discord is explicitly enabled and a bot token is configured.

The default mention-only policy uses slash commands and does not request Discord's privileged Message Content intent. An administrator choosing natural participation must also enable that privileged intent in the Discord Developer Portal; the worker should request it only when at least one enabled channel needs it.

Voice remains a later milestone. Discord's DAVE protocol is now required for ordinary voice calls, so voice will use a library/version with DAVE support and will remain separate from this text-only dependency.


## Current implementation and staging boundary

The shared chat-turn service, account-linking APIs, hashed single-use code storage, unlink/status endpoints and administrator channel-policy APIs are merged. The optional text worker now uses a separate hash-locked `discord.py 2.7.1` virtual environment, installed only when `ENABLE_DISCORD=true` and `DISCORD_TOKEN` is configured. With Discord disabled, the startup check exits without installing the package or opening a gateway connection.

Users generate a 10-minute one-time code in Orinoco Account settings and consume it with `/link` in a direct message. `/unlink` and `/status` are also DM-only. Administrators manage channel allowlists in Account settings; unconfigured channels and all DMs are ignored. Each linked user's conversation is stored separately per guild/channel and is removed from the mapping when they unlink; the underlying Orinoco conversation remains in their account.

The worker has a bounded queue, duplicate-event suppression, per-user/channel rate limits, bot/webhook filtering, a message-size cap and a final link/channel-policy recheck before sending. It does not log message content, prompts, replies, link codes or the bot token. Discord replies use the shared local model, private memories and account preferences; web research is off by default for Discord.

The worker code and UI still require staging with a real bot token and an approved Discord test server. Do not paste the token into ChatGPT or commit it. Voice remains out of scope for this text-worker milestone.


## Text worker implementation notes

The optional worker is supervised by the container but exits immediately when Discord is disabled. When enabled with a token, it installs `requirements-discord.lock` into a data-directory virtual environment using hashes and starts the `discord.py` text adapter. The core runtime requirements remain Discord-free.

Account linking is initiated from Account settings; the 10-minute code is consumed by a DM-only `/link` command. The account settings UI also exposes unlink/status and administrator channel allowlist controls. The worker ignores DMs for chat, unconfigured/disabled channels, bots and webhooks; mention-only is the default. It uses a bounded queue, deduplication and rate limits, and checks link/policy revocation again before replying.

Natural participation requests the privileged Message Content intent only when an enabled channel is configured for that mode. The bot must also have that intent enabled in the Discord Developer Portal. Restart Orinoco after adding or removing natural-participation channels so the gateway intents are recalculated. The worker reports a safe configuration error if Discord rejects the privileged intent. No voice extras are installed in this text milestone.


The bot needs the `bot` and `applications.commands` OAuth scopes, plus channel permissions to view the configured channel, read message history and send messages. The bot token is configured only through the hidden `DISCORD_TOKEN` runtime setting. Do not paste it into ChatGPT or a repository.
