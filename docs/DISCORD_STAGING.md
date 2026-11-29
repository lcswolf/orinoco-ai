# Discord staging runbook

This runbook covers a disposable test of the merged Discord text integration. It does not authorise deployment to a production host, use of real user data, or changes to the existing game-server VPS.

## 1. Publish a staging-only image

1. Merge the manual staging publisher PR.
2. Open GitHub Actions → **Publish Discord staging image**.
3. Select the `main` branch and run the workflow.
4. Wait for the build to finish. Record the full image tag and digest from the workflow output:
   `ghcr.io/lcswolf/orinoco-ai:staging-discord-<full-source-sha>`.
5. Do not use or update the shared `stable` tag for this test.

The workflow is restricted to `main`, uses pinned actions, and publishes a staging-specific tag only. It does not deploy the image.

## 2. Prepare a disposable Panel host

Use a separate, disposable Linux host with Pterodactyl Panel 1.13.0 and Wings, a dedicated test Nest/server allocation, and no production data. Before creating any billable host, confirm the region and a maximum spend limit. Do not use the existing game-server VPS.

Import or review the Orinoco Egg as described in the [Panel test plan](PTERODACTYL_TEST_PLAN.md). For the staging server, set the server's Docker image override to the exact staging image tag from step 1; do not replace the Egg's immutable pinned image in the repository.

Start with Discord disabled and complete the app-only smoke test first. Verify health/readiness, persistence, non-root runtime and Ollama loopback before enabling Discord.

## 3. Configure the Discord bot privately

1. Create a dedicated test application and bot in the Discord Developer Portal.
2. Invite it to a private test guild using the `bot` and `applications.commands` OAuth scopes, with only the required channel permissions: view channel, read message history and send messages.
3. Keep the bot token private. In the Pterodactyl server variables, set `DISCORD_TOKEN` as a hidden secret and `ENABLE_DISCORD=true`. Never paste the token into ChatGPT, issue comments, repository files or logs.
4. Restart Orinoco. The optional hash-locked Discord environment is installed on first enabled startup.
5. In Orinoco, create two dummy accounts and use each account's settings to generate a one-time link code. Use `/link` in a direct message with the bot; never post codes in a server channel.
6. As Orinoco administrator, allowlist one test guild/channel and keep the response mode at mention-only initially. DMs and unconfigured channels should remain denied.

For natural participation, first enable Message Content Intent in the Discord Developer Portal, configure the channel mode in Orinoco, and restart the server so gateway intents are recalculated.

## 4. Acceptance tests

- Verify the bot responds only in the explicitly allowlisted channel and only when mentioned in mention-only mode.
- Link two separate dummy users and verify their conversations, memories, documents and preferences are isolated.
- Check Welsh and English behaviour using each account's language preference.
- Exercise duplicate events, queue saturation, rate limits, worker restart and gateway reconnect.
- Unlink a user and disable the channel while a reply is queued; confirm no reply is emitted after revocation.
- Confirm logs contain no bot token, link code, message body, prompt or generated response.
- Stop the staging server and revoke/delete the test bot token after the test.

## 5. Voice

Voice is not part of this acceptance. It will be a separate milestone with explicit activation, no continuous listening, and its own privacy and resource tests.
