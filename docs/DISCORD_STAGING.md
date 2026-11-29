# Discord staging runbook

This runbook covers a disposable test of the merged Discord text integration. It does not authorise production deployment, use of real user data, or changes to the existing game-server VPS.

## 1. Published staging image

The manual staging publisher completed successfully for this source revision:

- Source commit: 75eadab54fa58aba3d48ad1a1445b748539b2ad2
- Image: ghcr.io/lcswolf/orinoco-ai:staging-discord-75eadab54fa58aba3d48ad1a1445b748539b2ad2
- OCI digest: sha256:ec51b76a3606321568f9389f389a460d975d77b315681d44fed77cb49c512dc8
- [Workflow run 46253334044](https://github.com/lcswolf/orinoco-ai/actions/runs/46253334044) completed successfully.

Publishing creates an image only; it does not deploy it, provision a VPS, connect a bot or verify anonymous GHCR pulls. If source changes before testing, publish a new image and record its exact tag/digest. Do not substitute :stable or an older Egg-pinned image.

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
6. In each dummy Orinoco account, generate a 10-minute one-time link code. Consume it using /link in a direct message with the bot. Never post codes in a server channel.
7. As Orinoco administrator, allowlist one test guild/channel and keep its mode at mention-only initially. Unconfigured channels remain denied.

For natural participation, enable Message Content Intent in the Discord Developer Portal, change the allowlisted channel's policy in Orinoco, and restart the server so gateway intents are recalculated.

## 5. Acceptance checklist

- [ ] Bot responds only in the explicitly allowlisted channel.
- [ ] Mention-only mode ignores ordinary messages and responds when mentioned.
- [ ] Natural mode works only in the explicitly configured channel with Message Content Intent enabled.
- [ ] DMs are ignored for chat; DM-only /link, /unlink and /status commands work.
- [ ] Two dummy users have isolated conversations, memories, documents and preferences.
- [ ] Welsh and English preferences are respected; record actual quality and weak examples.
- [ ] Duplicate events do not create duplicate generations/replies.
- [ ] Queue saturation and rate limits are bounded and fail gracefully.
- [ ] Worker restart and gateway reconnect recover without taking down web chat.
- [ ] Unlinking a user or disabling a channel while work is queued prevents a stale reply.
- [ ] Logs contain no bot token, link code, message body, prompt or generated response.
- [ ] Processing acknowledgements are marked Not implemented / Not tested until issue #56 is completed.
- [ ] Voice is marked Not implemented / Not tested.

## 6. Stop and record

Record source commit, image tag/digest, host region/specification, Panel/Wings versions, container CPU/RAM limits, model, and Pass/Fail/Not tested for each checklist item. Capture startup time, model cold-start time, response latency, peak RAM and disk use. Do not include secrets or user content.

Stop Orinoco, revoke/delete the test bot token and remove test accounts/data. Confirm whether attached storage, reserved IPs or other resources continue billing after the VM is powered off; deleting the instance alone may not remove separately billable resources. Delete any unneeded billable resources after retaining the test results.

## 7. Voice

Voice is not part of this acceptance and is not implemented. It will require a separate design, explicit activation, no continuous listening, Welsh/English speech recognition and output, and dedicated privacy/resource tests.
