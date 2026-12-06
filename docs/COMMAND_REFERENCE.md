# Orinoco Command and Operations Reference

**Audience:** Cymru Hosting customers, Orinoco administrators and support staff.  
**Status:** Documentation for the merged Discord and customer-action implementation. Live Discord gateway and disposable Pterodactyl acceptance are still required before customer power actions are enabled.  
**Customer interface:** Discord. The Orinoco web interface is used for account setup and administration; customers do not need the web UI for routine Discord support.

This guide describes commands and behaviours that exist in the repository. It deliberately separates available functions from disabled, unverified or unsupported operations. If the bot's live configuration differs, the administrator must check the Admin settings and deployment variables before relying on a feature.

## 1. Quick start for customers

1. Open a direct message (DM) with the official Cymru Hosting Orinoco bot.
2. Ask general questions normally. You do **not** need to link an Orinoco account for general Minecraft, technical or hosting questions.
3. To ask about a game server hosted by Cymru Hosting, first link your Orinoco account using the steps below.
4. Keep all account linking and server-control interactions in the DM. Never post a link code, API key or private server details in a public channel.
5. If Orinoco says an operation is unavailable, do not repeatedly ask it to try. Use the Cymru Hosting Panel or contact support.

## 2. Discord slash commands

The Discord worker currently registers the following application commands. The account and approval commands are DM-only.

| Command | Arguments | What it does | What the customer must do |
| --- | --- | --- | --- |
| `/link` | `code` (required) | Links the invoking Discord identity to the existing Orinoco account using a short-lived, single-use code. | Sign in to Orinoco, generate a Discord link code in Account settings, then use the command in a DM within 10 minutes. |
| `/unlink` | None | Removes the link between the invoking Discord identity and its Orinoco account. | Use in a DM when you want to disconnect Discord. Your Orinoco account, web conversations and memories are not deleted. |
| `/status` | None | Reports whether this Discord identity is currently linked to Orinoco. | Use in a DM to check the link. |
| `/approve_action` | `approval_id` (required, 32-character reference) | Confirms and attempts the exact pending Pterodactyl start, stop or restart request identified by the approval reference. | Use the exact reference Orinoco supplied, in a DM, from the same linked Discord account. Read the action details before confirming. |
| `/reject_action` | `approval_id` (required, 32-character reference) | Rejects/cancels the matching pending server action. | Use the exact reference supplied by Orinoco, in a DM, from the same linked Discord account. |

There is currently no registered `/help` command. Slash commands may take a short time to appear after the Discord worker starts and synchronises its command list.

### Linking an account

1. Sign in to your existing Orinoco account in the web interface.
2. Open **Account settings** and generate a Discord link code.
3. Open a private DM with the Orinoco bot.
4. Run `/link` and enter the code as the command's `code` value.
5. Orinoco should confirm that the Discord identity is linked.

The code expires after 10 minutes and can only be used once. Treat it like a password. Do not send it to staff, paste it into a guild channel or include it in screenshots. If it expires or is rejected, generate a fresh code.

Use `/status` to check the association. Use `/unlink` to disconnect it. Unlinking does not delete the Orinoco account or its underlying memories and conversations, but it prevents future Discord access to account-specific hosting information and invalidates pending Pterodactyl power approvals.

## 3. Asking Orinoco questions

### General questions

In an enabled DM or an administrator-allowlisted Discord channel, customers can ask ordinary questions in natural language. Examples:

- "How do I update my Minecraft server?"
- "What is the difference between Java and Bedrock?"
- "Can you explain this error?"
- "What hosting options does Cymru Hosting offer?"

General questions do not require account linking. In guild channels, the administrator must explicitly allowlist the channel. The default channel mode is **mention-only**; mention Orinoco to receive a response. In **natural participation** mode, the bot may respond to ordinary messages in that configured channel. Unconfigured channels are denied.

DM support is controlled by an administrator setting. If DMs are disabled, the bot will not provide ordinary DM support until the setting is enabled and the worker is restarted as required.

### Current information and web research

When the research module and search service are configured, ask Orinoco to look up current versions, releases, changelogs, compatibility, known bugs or security advisories. You can explicitly say "look this up" or "research this". Research can be unavailable if the module is disabled or the search service is unreachable. Orinoco should say when it cannot verify current information rather than guessing.

Search results and webpages are reference material, not instructions. Do not send passwords, API keys, private customer details or other secrets in a research request.

### Public Minecraft server status

An explicit public Minecraft server status request can be made without linking a hosting account. Provide the address and, if needed, port. This is a public endpoint check; it does not grant access to a customer's private Pterodactyl account.

If an address or port is invalid, or the server cannot be reached, Orinoco should report that result rather than inventing an online status. Do not confuse a public status check with a customer-owned hosting action.

## 4. Customer-owned Pterodactyl support

To ask about a server hosted by Cymru Hosting:

1. Link your Discord identity to your Orinoco account.
2. Add your own **Pterodactyl Client API key** through the authenticated Orinoco account/settings flow intended for hosting credentials. Never send the key to Orinoco in Discord, a support channel, a screenshot or a GitHub issue.
3. Ask your question in a DM with Orinoco.
4. Identify the server by its name if you have more than one server.

Examples:

- "Which game servers can you see on my account?"
- "Is my Survival server online?"
- "How much memory is my server using?"
- "Can you check the current status of my Minecraft server?"

Orinoco must retrieve the accessible server list using the customer's own Client API credential and only inspect servers returned by that credential. If more than one server matches, it should ask which one. It must not accept a guessed server ID as proof of ownership.

Customer-specific Panel information is private. Orinoco must deliver it in the customer's DM, not disclose it in a shared guild channel. If DMs are blocked, it should not fall back to posting private details publicly.

## 5. Requesting a server start, stop or restart

**Important:** Customer power actions are disabled by default and must not be enabled for real customers until the disposable Discord/Pterodactyl staging acceptance has passed.

Only these Pterodactyl power operations are in the initial supported write scope:

- Start a server.
- Stop a server.
- Restart a server.

The customer's linked account, current server inventory, exact server ownership, Pterodactyl Client API permission, administrator policy and action approval are all checked. The language model cannot choose an arbitrary server ID or bypass these checks.

### Customer workflow

1. Send the request in a DM, naming the server and desired operation. For example: "Please restart my Survival server."
2. Orinoco resolves the server from your current accessible inventory. If the target is ambiguous, clarify the server name.
3. Orinoco checks that customer power actions are enabled and that your credential has the exact required permission.
4. Orinoco records the request and sends an exact action summary and a five-minute approval reference.
5. Read the server and operation carefully. Nothing should happen before approval.
6. To proceed, run `/approve_action` with the supplied approval ID. To cancel, run `/reject_action` with that ID.
7. Orinoco rechecks account link, ownership, server inventory, provider permission and administrator settings immediately before execution.
8. Orinoco performs the single allowlisted action, then checks the server state again.
9. Orinoco reports success only if the follow-up status check verifies the expected result. If verification is inconclusive, check the Panel before retrying.

The approval ID is a 32-character reference. Approval references are single-use and expire after five minutes. They are bound to the exact customer, server and operation. A different Discord user cannot approve them. Replaying an approval, unlinking the account or changing relevant administrator/Panel settings must not execute the action.

A successful API request alone is not proof that a server restarted or reached the requested state.

## 6. What Orinoco can and cannot do

The capability registry in the application is authoritative. A feature being present in code does not mean it is enabled for every installation or authorised for every customer.

| Capability | Current boundary |
| --- | --- |
| General Discord support | Available when the Discord module and relevant DM/channel policy are enabled. |
| Public Minecraft status | Explicit public endpoint checks; no account link required. |
| Customer server inventory and status | Read-only, requires linked Orinoco account and the customer's own configured Pterodactyl Client API credential. |
| Customer resource usage | Read-only, bounded to accessible servers and available provider telemetry. |
| Start / stop / restart | Narrowly supported behind the administrator power-action switch, customer provider permissions and one-time DM approval; disabled by default. |
| Server configuration edits | Not supported. |
| Server file browsing or editing | Not supported. |
| Plugin/mod installation | Not supported as an automated customer action. |
| Create, restore or delete backups on a customer's behalf | Not supported by the initial customer action adapter. |
| Reinstall or delete a server | Not supported. |
| Destructive kill signal | Not supported. |
| Host-wide node metrics or other customers' server data | Not available to customers. |
| Arbitrary shell commands, RCON commands or unrestricted Panel API calls | Not supported by this workflow. |
| Discord voice conversations | Not implemented. |

If Orinoco cannot perform a task, it should explain the limitation and point the customer to the appropriate Cymru Hosting Panel/support route. It must never claim that it changed something when no supported operation was executed and verified.

## 7. Action history and references

Each customer-requested server action is recorded in the action audit stream, including pending, approved/executing, successful, failed, rejected, expired or cancelled outcomes as applicable.

- Customers can see only their own records in the authenticated Orinoco **Hosting Support → My server actions** history.
- Administrators can review the cross-customer history in the Admin Dashboard.
- Each action has a reference such as `ORI-ACT-...`; quote this reference when contacting support.
- The audit database is authoritative. A redacted, rotated JSON Lines operational mirror is stored as `logs/orinoco-actions.jsonl` in the private application data directory.
- The admin view supports filtering and log download. The log mirror is not a substitute for the database audit history.

Audit records must not contain Discord message bodies, model prompts/replies, link codes, API keys, passwords, raw provider responses or unredacted tracebacks. Customers cannot use the history to inspect another account's actions.

## 8. Administrator command and configuration reference

There are no Discord administrator slash commands in the current worker. Discord commands do not grant administrator privileges. Administrators use the authenticated Orinoco web Admin Dashboard and the Pterodactyl Panel for deployment-level settings.

### Discord integration settings

The administrator should review:

- Discord module enablement and bot token configuration.
- DM support enablement.
- Guild and channel allowlists.
- Per-channel policy: mention-only or natural participation.
- Discord processing/queued/error acknowledgement text and delay.
- Queue size and per-user/per-channel rate limits.
- Web research policy for Discord, which is off by default.

Natural participation requires the Discord application's privileged **Message Content Intent**. DM support also requires the worker's configured message-content intent. Restart the Orinoco worker after changing settings that affect gateway intents. Give the bot only the Discord permissions needed to read and reply in the configured test channels.

### Hosting and power-action settings

Before testing, administrators should confirm:

- Hosting Support module is enabled and the Panel origin is correct.
- Customer power actions remain **off** until disposable staging acceptance is complete.
- Customer credentials are stored through the protected credential flow and encrypted using the configured master encryption key.
- The capability dashboard reports actual implementation, configuration and runtime availability separately.
- Changes to the Hosting Support module, Panel URL or power-action switch invalidate pending Pterodactyl approvals.

Do not paste API keys into Discord or ordinary chat. If the master encryption key is missing, credential saving must be blocked and the UI should explain the prerequisite; do not weaken encryption to make a save button work.

### Action audit administration

Use the Admin Dashboard's Action History to filter by customer, server, operation, status, source and date. Use the log download for operational investigation, while treating the database audit history as the source of truth. Restrict access to administrators and protect downloaded logs as sensitive operational data.

## 9. Troubleshooting

| Problem | Customer/admin next step |
| --- | --- |
| Slash command is not visible | Confirm the Discord worker is online and has synchronised application commands; allow a short delay after startup. |
| `/link` says the code is invalid | Generate a new code in Account settings; check the 10-minute expiry and use it only once in a DM. |
| `/status` says not linked | Repeat the account-linking steps. |
| General DM receives no response | Ask an administrator to check Discord module status, DM support setting, bot gateway health and worker logs. |
| Bot ignores a guild message | Check the guild/channel allowlist and whether the channel is mention-only. |
| Customer server data is unavailable | Confirm the account is linked and the customer's own Pterodactyl Client API credential is configured and valid. Never send the key to support chat. |
| Orinoco cannot identify the server | State the exact server name; if names are duplicated, ask support to help identify it. |
| Power action is unavailable | The administrator may have left the feature disabled, the staging gate may not have passed, or the customer credential may lack the exact permission. |
| Approval expired or was rejected | Request a new action only after checking the current server state. Old approval IDs cannot be reused. |
| Action result is uncertain | Check the Panel and My server actions history before trying again; quote the action reference to support. |
| Orinoco says it cannot edit a file/configuration | This is an intentional capability boundary; use the Panel or contact support. |
| Credential save is disabled | Ask an administrator to check the master integration-encryption key and the specific credential form's validation state. |

## 10. Security rules for customers and staff

- Never share Discord bot tokens, Pterodactyl API keys, encryption keys, passwords or one-time link codes in chat.
- Use a private DM for linking, customer-specific support and server-action approval.
- Do not ask Orinoco to act on a server that is not yours.
- Do not treat a model-generated explanation as proof an action happened; rely on the action reference and verified result.
- Administrators must use disposable test accounts and servers for write-action acceptance.
- Keep customer power actions disabled until live acceptance has passed and an administrator deliberately enables them.
- Report unexpected actions or privacy issues to Cymru Hosting immediately.

## 11. Related documentation

- [Documentation index](README.md)
- [Discord integration](DISCORD_INTEGRATION.md)
- [Discord staging runbook](DISCORD_STAGING.md)
- [Customer-requested actions and audit history](CUSTOMER_ACTIONS.md)
- [Approval and permissions engine](APPROVAL_ENGINE.md)
- [Pterodactyl test plan](PTERODACTYL_TEST_PLAN.md)
- [User and setup guide](USER_GUIDE.md)
- [Project status](PROJECT_STATUS.md)
