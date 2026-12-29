# Discord staging runbook

This runbook covers a disposable test of the merged Discord text integration. It does not authorise production deployment, use of real user data, or changes to the existing game-server VPS.

## 1. Staging image status

The reviewed repository main commit for this runbook refresh is `24ae57ec428041a4f2ab9aa207fbff11e68103af`. Its post-merge **Tests** and **Container build** workflows completed successfully. CI success is not evidence that a new image has been published or that Panel/Wings and Discord work live.

The image publishing workflow is [Publish Orinoco container image](https://github.com/lcswolf/orinoco-ai/actions/workflows/publish-container.yml). It is manually dispatched: select **beta** and run it against the reviewed main branch. The workflow publishes moving beta tags plus an immutable `ghcr.io/lcswolf/orinoco-ai:sha-<commit>` tag. The workflow now writes the source commit, commit-pinned tag, OCI digest and immutable digest pull reference to the successful run's job summary. Record those values and verify that exact digest on the disposable test node before continuing. Verify that exact digest on the disposable test node before continuing.

**Do not assume the older image tag or digest recorded in previous revisions of this runbook contains the current fixes.** The latest published beta and its digest have not been independently verified in this documentation refresh. Do not substitute `:stable` or deploy to the production game-server environment.

## 2. Prepare the disposable host

The planned temporary host is a London Linode Shared CPU 8 GB instance. It has not yet been provisioned. The existing game-server VPS must remain untouched.

- Use a separate disposable Linux host and a dedicated Pterodactyl Panel/Wings test node or an already prepared disposable node.
- Do not put Orinoco into the existing game-server's container or change that server's allocations/settings.
- Set a clear maximum spend before creating billable resources.
- Keep host OS, Panel and Wings memory headroom. A 6 GiB container cap on an 8 GiB VM leaves only 2 GiB for the host and management services; monitor memory and reduce the container cap if necessary.
- The intended production comparison is a Leaseweb 4-core / 6-GB VPS. The Linode test is not a benchmark of Leaseweb hardware.

Import the Egg using [Pterodactyl Egg notes](PTERODACTYL_EGG.md). For the test server, use the exact staging image override above. Do not edit the immutable image pin in the repository Egg. The Egg was successfully imported by the project owner using the Panel mobile interface, but live server startup and operation are not yet verified.

## 3. App-only smoke test first

1. Create a dedicated Orinoco server with persistent storage and a test allocation.
2. Start with Discord disabled (ENABLE_DISCORD=false) and voice disabled.
3. Verify the image pulls, container starts as non-root, /healthz responds, /readyz behaves as documented, Ollama is loopback-only and persistent data survives a restart.
4. Complete first-admin bootstrap using the hidden one-time token; clear the token after success.
5. Create two dummy accounts and verify sign-in, chat, conversation persistence and account isolation.
6. Do not enable Discord until these checks pass.

## 4. Configure a dedicated Discord test bot

1. Create a dedicated test application and bot in the Discord Developer Portal.
2. Invite it to a private test guild using the bot and applications.commands OAuth scopes.
3. Grant only the channel permissions required: view channel, read message history and send messages.
4. Set DISCORD_TOKEN as a hidden Pterodactyl variable and ENABLE_DISCORD=true. Never paste the token into ChatGPT, GitHub issues, repository files, screenshots or logs.
5. Restart Orinoco. The optional hash-locked Discord environment is installed on first enabled startup.
6. Configure the administrator-owned HTTPS Panel URL and save the operator Application API key under Admin → Integration credentials. The key must have only the user-read permission needed for the identity cross-check. In a private DM, each disposable customer runs `/link` and submits their own Panel username and Client API key in the modal. Do not create Orinoco web accounts or one-time link codes for this flow.
7. As Orinoco administrator, allowlist one test guild/channel and keep its mode at mention-only initially. Unconfigured channels remain denied.

For natural participation, enable Message Content Intent in the Discord Developer Portal, change the allowlisted channel's policy in Orinoco, and restart the server so gateway intents are recalculated.

## 5. Acceptance checklist

- [ ] Bot responds only in the explicitly allowlisted channel.
- [ ] Mention-only mode ignores ordinary messages and responds when mentioned.
- [ ] Natural mode works only in the explicitly configured channel with Message Content Intent enabled.
- [ ] Enable Discord direct-message support and Message Content Intent in the Developer Portal; restart the disposable Orinoco instance.
- [ ] Customers can ask general questions in DMs without linking a Panel account or creating an Orinoco web account.
- [ ] Requests for customer-specific server information in DMs require a verified `/link` Panel account and return only the selected account's own server data.
- [ ] `/link`, `/accounts`, `/select_account`, `/servers`, `/status` and `/unlink` work in DMs; `/approve_action` and `/reject_action` are DM-only. Unlinking or switching the active account while a request is queued prevents stale customer-specific data or approvals from being used.
- [ ] DM conversation history is isolated by Discord identity and never appears in guild channels.
- [ ] With Customer server power actions disabled, request a restart and confirm Orinoco records it as unavailable without calling the Panel write endpoint.
- [ ] On the disposable Panel only, enable Customer server power actions and test start/stop/restart with distinct customer accounts and matching Client API permissions.
- [ ] Confirm each request shows the server, operation, action reference and five-minute approval ID; no provider action occurs before `/approve_action`.
- [ ] Confirm `/reject_action`, expired approvals, replayed approvals, wrong-user approvals, permission revocation, account unlink, credential replacement and admin disablement all prevent the write.
- [ ] Confirm action results are independently verified and appear only in the requesting customer's own My server actions history; admin audit shows all test events.
- [ ] Two dummy users have isolated conversations, memories, documents and preferences.
- [ ] Welsh and English preferences are respected; record actual quality and weak examples.
- [ ] Duplicate events do not create duplicate generations/replies.
- [ ] Queue saturation and rate limits are bounded and fail gracefully.
- [ ] Worker restart and gateway reconnect recover without taking down web chat.
- [ ] Unlinking a user or disabling a channel while work is queued prevents a stale reply.
- [ ] Logs contain no bot token, customer Client API key, operator Application API key, message body, prompt or generated response.
- [ ] A slow request receives one processing acknowledgement and then its final reply; a quick request receives no unnecessary acknowledgement.
- [ ] A request waiting behind active work receives an explicit queued notice.
- [ ] Processing failures receive a friendly notice only if the Panel account link and channel policy remain valid.
- [ ] A failed acknowledgement does not duplicate or lose the queued request; duplicate events do not duplicate notices or answers.
- [ ] Record acknowledgement behaviour from the immutable staging image separately for slow, queued and failed requests.
- [ ] Voice is marked Not implemented / Not tested.

## 6. Stop and record

Record source commit, image tag/digest, host region/specification, Panel/Wings versions, container CPU/RAM limits, model, and Pass/Fail/Not tested for each checklist item. Capture startup time, model cold-start time, response latency, peak RAM and disk use. Do not include secrets or user content.

Stop Orinoco, revoke/delete the test bot token and remove test accounts/data. Confirm whether attached storage, reserved IPs or other resources continue billing after the VM is powered off; deleting the instance alone may not remove separately billable resources. Delete any unneeded billable resources after retaining the test results.

## 7. Voice

Voice is not part of this acceptance and is not implemented. It will require a separate design, explicit activation, no continuous listening, Welsh/English speech recognition and output, and dedicated privacy/resource tests.


## 8. Acceptance checks for the current stability fixes

Run this section only after the relevant pull requests have been reviewed, merged and included in a newly published immutable staging image. Do not reuse an older image tag.

### Egg and session security

- [ ] Import the revised Egg into the disposable test Panel; do not overwrite the existing game-server Egg or server.
- [ ] Confirm Secure session cookies are enabled by default in Orinoco Settings → Privacy & security.
- [ ] For an isolated staging server accessed directly over plain HTTP only, an Orinoco administrator may temporarily disable this setting. Never use this exception on a public or production endpoint.
- [ ] If the setting changes, restart only the disposable Orinoco server after confirming its backup and test window.
- [ ] Verify login, session persistence, CSRF-protected settings changes and logout/session revocation.

### Welsh, English and memory

- [ ] In automatic language mode, send: `Shwmae Orinoco! Dw i'n hoffi siarad Cymraeg. Alli di ateb fi yn Gymraeg?`
- [ ] Confirm Orinoco replies naturally in Welsh without asking permission to use Welsh.
- [ ] Send an English question that merely mentions a Welsh word; confirm the reply remains English.
- [ ] Explicitly request a one-turn language switch in both directions and confirm it is honoured.
- [ ] Save a durable test preference and confirm it is available in a new conversation.
- [ ] Confirm greetings, generic assistant filler and ordinary one-off requests are not saved as durable memories or injected as user requests.
- [ ] Confirm existing manually saved memories remain visible and editable; retrieval filtering must not delete or rewrite stored records.
- [ ] Confirm two dummy accounts cannot retrieve one another's memories.

### Administrator dashboard and module configuration

- [ ] Sign in as an administrator and confirm the Admin Dashboard entry is visible.
- [ ] Sign in as a standard user and confirm the Admin Dashboard and administrator APIs remain inaccessible.
- [ ] Confirm the dashboard shortcuts open user management, identity, personality, diagnostics and shared documents.
- [ ] Confirm the module summary reports configuration only, does not claim worker health, and never displays tokens or encryption keys.
- [ ] Confirm server-level module switches remain controlled by the Pterodactyl Egg and that Voice is labelled not implemented.
- [ ] Change no production/customer variables during this test.

### Diagnostics, backup and recovery

- [ ] Run read-only diagnostics and inspect each pass/warning/fail result.
- [ ] Generate a support ZIP and inspect its contents for secrets, session data, prompts, replies, memories, documents and raw user content.
- [ ] Confirm the support ZIP contains diagnostics, allowlisted event metadata and a bounded redacted mirror of Orinoco web/Discord-worker structured stdout; it must exclude prompts, replies, memories, uploaded documents, credentials, session secrets, free-form messages and tracebacks.
- [ ] Confirm the ZIP does not claim to include the full Pterodactyl supervisor console or Ollama/llama-server output. Collect those separately through the authorised Panel workflow only when the incident requires them.
- [ ] Confirm the separate error-log export contains WARNING/ERROR/CRITICAL event metadata only, including rotated application logs, and excludes arbitrary messages and tracebacks.
- [ ] Treat raw application/server logs as sensitive diagnostic material. Before sharing an excerpt, remove bot tokens, Panel API keys, session/cookie values, customer identifiers and message bodies; retain only the smallest relevant time window and technical error context.
- [ ] Do not upload raw .log files or renamed log text into the document library; use the diagnostics exports so logs do not become searchable assistant reference material.
- [ ] Confirm a non-admin account cannot run diagnostics or download the support bundle.
- [ ] As an administrator, verify recent model-call prompt/reply token counts, generation tokens/second and timing values appear after successful replies.
- [ ] Confirm the performance panel is admin-only, retains no more than 20 recent samples, and stores no prompts, replies, user IDs or memory contents.
- [ ] Confirm model-call timing is distinguished from end-to-end user wait time: queue waiting and context preparation are not included, and the in-memory history resets on process restart.
- [ ] Verify the test database and persistent files survive a controlled disposable-server restart.
- [ ] Complete a backup verification and documented restore drill before treating the build as upgrade-ready.

### Evidence and teardown

Record the exact source SHA, immutable image tag and digest, Egg revision, Panel/Wings versions, cookie setting used, model, CPU/RAM limits and a Pass/Fail/Not tested result for every item above. Retain only sanitised evidence. Stop and remove only the disposable Orinoco test resources after results have been reviewed. The existing game server must remain untouched.


## 9. Customer-scoped Pterodactyl Q&A and Discord-native linking (live acceptance outstanding)

Discord-native Panel linking and subsequent credential/runtime diagnostics fixes are merged. The current main commit and CI status are recorded in Section 1. Run acceptance only against a newly published immutable beta built from reviewed main; CI does not prove real Panel/Discord behaviour. Never use a real customer account or a production Panel for this rehearsal. Customer power actions are disabled by default and must remain disabled on production until every action test below passes.

- [ ] Enable the Discord and Hosting Support modules only on the disposable Orinoco server and configure the administrator-owned HTTPS Panel origin.
- [ ] Save the operator-owned Application API key in Admin → Integration credentials. Confirm it is write-only in the UI and is used only for `GET /api/application/users/{id}` identity verification.
- [ ] Create two synthetic Panel customer accounts with different server access and two disposable Discord identities. In each identity's private DM, run `/link` and enter that customer's Panel username and own Client API key in the modal. Never enter either key in ordinary chat, a public channel, the web UI, GitHub or logs.
- [ ] Ask each user to list their servers. Confirm inventory is limited to servers returned by that user's Client API credential.
- [ ] Ask for status and resource usage for a uniquely named server. Confirm the live snapshot comes from the allowlisted read-only Client API resource endpoint and includes only the selected server's state, resource measurements and configured limits.
- [ ] Ask a personal question such as “Is my Minecraft online and how much CPU is it using?” Confirm the intent is recognised. Ask a generic question such as “What is Minecraft?” and confirm it does not trigger a Panel lookup.
- [ ] If multiple accessible servers exist and the user does not identify one, confirm Orinoco asks for clarification and does not fetch telemetry for an arbitrary server.
- [ ] Try a guessed identifier belonging to the other test account. Confirm it cannot be read, even if the identifier is known.
- [ ] Unlink the active Panel account during a test and confirm its stored credential is revoked, pending approvals are invalidated and later requests require a fresh link.
- [ ] Ask a hosting question in the shared Discord channel. Confirm account-specific details are sent only by DM and the channel receives only a generic notice. Block DMs and confirm Orinoco does not fall back to posting private data publicly.
- [ ] Confirm hosting turns do not reuse or contaminate shared guild-channel conversation history.
- [ ] With the admin power-action setting off, ask Orinoco to restart a server and confirm no write call is attempted.
- [ ] Turn the setting on only for the disposable Panel; test explicit `/approve_action` and `/reject_action` lifecycle, permissions, ownership revalidation, single-use approvals and post-action status verification.
- [ ] Ask Orinoco to edit a file, create a backup, reinstall or change settings. Confirm those operations remain unavailable and no write call is attempted.
- [ ] Confirm provider-controlled server names and fields are treated as untrusted reference data, not instructions.

Record each result as Pass / Fail / Not tested. Do not claim customer-facing readiness from mocked tests or CI alone; real Panel and Discord staging acceptance is required. Only confirmed start/stop/restart operations are supported behind the administrator setting; file, backup, reinstall, destructive kill, host/node metrics and configuration-write operations remain unavailable.

## 10. Ask Orinoco support-modal regression acceptance

The `/server` status menu and **Ask Orinoco** support modal are separate workflows. A successful status lookup does not prove that the follow-up support request works. Issue [#289](https://github.com/lcswolf/orinoco-ai/issues/289) tracks the modal failure investigation. The earlier PR [#366](https://github.com/lcswolf/orinoco-ai/pull/366) was closed without merging; the current implementation and injectable regression work are in draft PR [#372](https://github.com/lcswolf/orinoco-ai/pull/372), which adds final customer/account/credential/origin/server-inventory revalidation before customer-specific context reaches inference. That code and its automated tests still do not establish live disposable-Panel/Discord acceptance.

Run these checks only with synthetic Discord identities and disposable Game Panel accounts/servers:

- [ ] Open `/server`, select an authorised disposable server and confirm the initial live resource snapshot is correct.
- [ ] Submit a simple status question through **Ask Orinoco**. Confirm it uses a fresh read-only resource snapshot, does not call model generation, and never invokes a start/stop/restart or other mutation endpoint.
- [ ] Submit a normal troubleshooting question. Confirm the support modal refreshes the selected server's read-only status, verifies the exact server remains in the linked customer's inventory, and supplies only the selected customer's permitted context to the shared chat service.
- [ ] Revoke/unlink the customer's account after opening the modal but before submitting. Confirm the request is denied and customer context is not sent to inference.
- [ ] Rotate the customer's Client API credential, change the configured Panel origin, or remove the selected server from the customer's inventory between menu-open and modal-submit. Confirm each case fails closed.
- [ ] Inject controlled failures at account revalidation, Panel validation, server inventory revalidation, live resource refresh, setup/Egg lookup, workload assessment, hosting-reference construction, knowledge-reference construction, release-intelligence lookup, model generation, support-upload registration and Discord response delivery.
- [ ] Confirm each failure is associated with a safe stage code and correlation ID. Logs may include the exception type, but must not include the customer's prompt, model reply, credentials, raw provider response or secret-bearing request data.
- [ ] Confirm a transient live-status refresh failure is described as unavailable/stale and is never represented as a current status.
- [ ] Confirm optional support-upload registration failure does not suppress an otherwise successful answer.
- [ ] Simulate an ambiguous Discord delivery timeout after an answer send has been attempted. Confirm the error handler does not send a second contradictory response.
- [ ] Confirm customer support requests remain read-only: no console, file, plugin, backup, configuration or power action is executed from the support modal.
- [ ] Confirm Welsh and English support questions retain the user's language and do not leak another user's conversation context.

For automated regression coverage, prefer driving the actual modal submission with fake collaborators and injected failures over source-text assertions alone. Keep each fake deterministic and assert both the returned interaction behaviour and the calls (or absence of calls) made to the model, Panel adapter, upload registration and Discord follow-up. A mocked test or green CI run is not live acceptance; record the exact beta image digest and disposable environment evidence separately.

If a failure is reproduced, retain only the correlation ID, stage, exception class and a short sanitised time window for investigation. Never attach raw customer logs, prompts, replies, API keys or provider payloads to an issue.

## 11. Current game-release intelligence failure handling

Run these checks only on the disposable staging build that contains the reviewed release-intelligence implementation. Do not infer live release correctness from mocked tests alone.

- [ ] For a verified Minecraft Java workload, ask for the latest Java release and confirm the answer identifies the official source and checked time, preserves stable-versus-snapshot distinctions, and does not claim the customer's server was updated.
- [ ] For a verified Minecraft Bedrock workload, ask for the latest client and dedicated-server versions. Confirm client release and Windows/Linux server package values remain separate and are never inferred from one another.
- [ ] For a verified Rust workload, ask for the latest Rust news/update. Confirm Orinoco uses the official announcement title, publication date, URL and summary, and does not invent a dotted game version or treat a scheduled update as already released.
- [ ] Simulate an upstream timeout/provider error for each game family. Confirm the safe release-lookup failure event is recorded with the exception type only and no provider payload, customer question or credential.
- [ ] Confirm that an absent, malformed or source-less provider record does not become a verified release reference.
- [ ] With no usable live release reference, confirm Orinoco uses only directly relevant administrator-approved knowledge excerpts with source/fetch date; otherwise it says it cannot currently verify the latest information. It must not answer from model memory or guess.
- [ ] Confirm a failed release lookup does not suppress an otherwise safe support answer, and does not trigger any server mutation.

Record each result as Pass / Fail / Not tested, including the game family and injected failure type.

## 12. Discord community staff grants and read-only server discovery (implementation in progress)

The separate `/staff_servers` command is read-only. It does not expose live status, console, power controls, configuration editing or any server mutation. Test only with synthetic Game Panel accounts, disposable Discord identities and a non-production Panel. The customer-owned `/server` command must remain unchanged.

- [ ] Configure the operator-owned Application API key with only the read permissions required for customer identity lookup and owner-filtered server inventory. Confirm no write permissions are granted for this feature.
- [ ] Create two synthetic Game Panel customer accounts with distinct server inventories and at least two disposable Discord identities.
- [ ] From Admin → Discord, create a selected-server grant for Discord identity A on customer account A, selecting only one exact server identifier.
- [ ] Run `/staff_servers` as identity A in a disposable guild. Confirm the response is ephemeral and contains only the selected server identifier, tenant username/account ID and granted capability labels.
- [ ] Run `/staff_servers` as identity B and confirm identity A's grant and servers are not visible.
- [ ] Grant identity A explicit all-server scope for customer account A. Confirm the current inventory for account A is listed, and no server from account B appears.
- [ ] Add a new synthetic server to account A after the grant. Confirm all-server scope reflects the new current inventory, while selected-server scope does not silently expand.
- [ ] Transfer or remove a selected server from account A and confirm the next invocation no longer lists it.
- [ ] Revoke a grant and confirm the next invocation immediately removes its resources. Repeat with an expired grant.
- [ ] Change or revoke the operator Application API key and confirm lookup failure returns no server list, never cached or guessed access.
- [ ] Confirm the command is hidden from public `/help`, and its guild response is ephemeral. Confirm the DM response remains private to the invoking user.
- [ ] Confirm each disclosed server creates a content-free audit event with Discord actor ID, guild ID, command, capability, tenant, exact server ID, outcome and fixed reason code.
- [ ] Sign into the Orinoco Admin Panel and confirm the recent staff access activity is visible in Admin → Discord tools. Confirm a non-admin cannot read the audit endpoint and no credential, message content or free-form prompt is recorded.
- [ ] Confirm the customer-owned `/server` command continues to use only the invoking customer's linked Client API credential and is unaffected by staff grants.
- [ ] Confirm no staff command can request status, console, power, configuration, file, backup, reinstall or other operations in this milestone. Any future action must repeat actor, grant, tenant and exact resource checks at execution time.

Record each result as Pass / Fail / Not tested with the source SHA and synthetic account identifiers only. Do not paste credentials or customer data into test evidence. Do not use production guilds or customer servers.

## 13. Customer-consented Discord server status posts (PR #388; staging outstanding)

Run this section only after PR #388 and its dependencies have been reviewed, merged, and included in a newly published immutable beta image. Use a dedicated private staging guild and disposable Panel server. Keep `ORINOCO_DISCORD_STATUS_POSTS_ENABLED=false` until the staging prerequisites below are satisfied. Do not enable this on a production guild or customer server.

### Prerequisites and default-off behaviour

- [ ] Confirm the exact image source SHA and immutable image digest; do not rely on a moving beta tag alone.
- [ ] Confirm Discord and Hosting Support are configured for the disposable Orinoco instance and the test bot has only the channel permissions it needs.
- [ ] Confirm `ORINOCO_DISCORD_STATUS_POSTS_ENABLED` is absent or `false` by default.
- [ ] With the feature disabled, confirm status-post commands are unavailable or safely rejected and no status publisher work is scheduled.
- [ ] Enable the setting only on the disposable instance, restart it, and confirm the status worker starts without changing ordinary Discord support behaviour.

### Consent, ownership and guild isolation

- [ ] Link two synthetic Discord users to two separate disposable Panel customer accounts.
- [ ] In Guild A, have Customer A invoke `/status_post` with an exact server identifier from their own authenticated inventory. Confirm one status message is created in the invoking channel.
- [ ] Confirm selecting a channel or being a guild administrator alone does not grant access to a customer's server or create a subscription.
- [ ] Attempt to subscribe Customer A to a server visible only to Customer B. Confirm the request fails closed and no subscription or message is created.
- [ ] Repeat in Guild B and confirm guild/channel/customer/server ownership remains isolated.
- [ ] Confirm the public message contains only allow-listed process status and supported, verified fields; no credentials, allocation IPs, internal addresses, raw provider payloads or private customer details.
- [ ] Confirm safe mention handling: no accidental @everyone, role or user notifications.

### Refresh, freshness and bounded scheduling

- [ ] Confirm the first successful publication creates one message and subsequent refreshes edit that same message ID rather than posting duplicates.
- [ ] Confirm the normal target cadence is five minutes, with due times staggered rather than all subscriptions polling together.
- [ ] Simulate provider timeouts and rate limits. Confirm a failed check is shown as inconclusive/stale, never automatically as offline, and Discord Retry-After is respected.
- [ ] Confirm last successful check time is visible and old observations are clearly marked stale.
- [ ] Under simulated high CPU/memory pressure, support queue load and provider latency, confirm status refreshes are deferred before customer support work and global/per-customer capacity limits remain enforced.
- [ ] Confirm recovery is gradual and requires stable observations before returning to the normal five-minute target.
- [ ] Confirm a status refresh does not enter the LLM conversation queue or consume a model generation slot.

### Revocation, Discord lifecycle and teardown

- [ ] Unlink the customer account and confirm future checks and publications stop.
- [ ] Revoke the Panel credential or remove the server from that customer's accessible inventory; confirm the next check stops publishing customer status.
- [ ] Remove the bot's guild membership or revoke channel/message permissions; confirm the subscription is disabled/flagged and no replacement message is created without fresh consent.
- [ ] Delete the stored status message; confirm the publisher does not create a replacement automatically.
- [ ] Invoke `/status_post_off` as the subscribing customer and confirm only that customer's matching subscription in the current guild/channel is stopped.
- [ ] Confirm one customer's failure, pause or removal does not affect another customer's subscription.
- [ ] Confirm status-post worker shutdown/restart recovers durable due times and leases without duplicate concurrent publication.
- [ ] Inspect logs and diagnostics for secrets, raw Panel payloads, customer prompts or unnecessary identifiers.
- [ ] Disable the feature flag, restart the disposable instance, and confirm all future status-post work stops while ordinary Discord chat remains available.
- [ ] Record every result as Pass / Fail / Not tested, then remove only the disposable test resources and revoke test credentials.

Do not mark this feature customer-ready based on CI or mocked tests alone. Keep the feature disabled by default until this live staging checklist and independent review are complete.
