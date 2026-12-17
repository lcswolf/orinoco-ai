# Discord account linking for the Cymru Hosting Game Panel

Customers link their Cymru Hosting Game Panel account entirely through a private Discord DM. They do not need an Orinoco web account and must never enter a Game Panel Client API key in the Orinoco web interface.

## Administrator setup (internal integration terminology)

In the Orinoco administrator UI:

1. Enable the Discord and Hosting Support modules.
2. Set the operator-owned HTTPS Pterodactyl Panel URL in Hosting Support settings.
3. Open Admin → Integration credentials and select **Set up secure credential storage** if prompted. Orinoco generates a persistent master key in its private data directory; no terminal or Startup-variable editing is required. Back up the Orinoco data directory securely.
4. In Admin → Integration credentials, save the Pterodactyl **Application API key**.
5. Give that Application API key only the minimum permission required to read a single user record (the Application API user-read permission). Orinoco uses the fixed `GET /api/application/users/{id}` endpoint to cross-check the customer identity returned by the Client API.

The Application API key is operator-owned, write-only in the admin UI, encrypted at rest, and never sent to Discord, customers, model context, logs, or customer-facing API responses. The administrator API adapter in this release exposes only the fixed identity-read operation.

## Customer linking to the Cymru Hosting Game Panel

The customer opens a direct message with Orinoco and runs:

- `/link` — opens a private Discord modal asking for their Cymru Hosting Game Panel username and their own **Client API key**.

Orinoco:

1. Calls the configured Panel's Client API `/api/client/account` endpoint using the supplied Client API key.
2. Checks that the returned authenticated username matches the username entered in the modal.
3. Cross-checks the returned account ID and username using the operator Application API key.
4. Encrypts the customer Client API key and stores it against the Discord identity and verified Panel account ID.

The customer key is not accepted as a slash-command argument or through the Orinoco web UI. Failed attempts are rate-limited per Discord identity (five attempts per ten minutes). The key is never included in logs or audit events.

## Multiple Game Panel accounts

One Discord identity may link multiple Cymru Hosting Game Panel accounts. A given Game Panel account can be linked to only one Discord identity.

- `/accounts` — list linked usernames and the active account.
- `/select_account username` — choose the active account by exact Game Panel username.
- `/servers` — list servers visible to the active account.
- `/status` — show linked account count and active account.
- `/unlink username` — remove one account. If only one account is linked, the username can be omitted. If several are linked, the username is required.

Removing or replacing the active credential invalidates pending server-action approvals. Removing the final Game Panel account revokes Orinoco's stored active Client API credential.

## Customer Game Panel permissions

All customer server inventory and power actions continue through the selected customer's own Client API credential. The Application API key is never used to list customer servers or execute customer actions. Orinoco refreshes customer-visible inventory and permissions before actions and supports only the separately administrator-enabled start, stop, and restart workflow with explicit confirmation.

General Discord questions remain available without linking. Server-specific customer support requires a linked Cymru Hosting Game Panel account. Private account-specific information and actions remain in DMs.

## Migration from the previous web-link flow

Existing Orinoco web-account Discord links and web-stored Client API credentials are not automatically converted into Game Panel account links. Customers must use `/link` to establish a verified connection. This avoids silently assigning legacy credentials to a Discord identity or treating a previous Orinoco web-account link as proof of Panel account ownership.

The retired web-account Discord `GET /api/discord/status`, `POST /api/discord/link-code`, and `POST /api/discord/unlink` endpoints return HTTP 410; they no longer create or revoke customer links. The web-based customer `POST /api/hosting/connect` endpoint also returns HTTP 410 and directs customers to Discord. The admin Application API credential is configured separately under Admin → Integration credentials.

## Administrator acceptance checks before production

- Verify linking with a disposable Panel account and a disposable Discord identity.
- Confirm a mismatched username is rejected and no key appears in logs, bot messages, audit records, or the web UI.
- Link two Panel accounts to one Discord identity; switch between them and confirm inventory follows the selected Client API key.
- Confirm a Panel account cannot be linked to a second Discord identity.
- Confirm unlinking/replacing an active key invalidates pending approvals.
- Confirm the Application API key can read the user identity but is not used for customer server listing or power operations.
- Confirm general Discord questions work without linking, and server-specific requests require linking.
- Test in a staging Discord server and disposable Pterodactyl environment before production rollout.

## Administrator-only: troubleshooting API credentials

- The operator key entered under Admin → Integration credentials must be a Pterodactyl **Application API key** beginning with `ptla_`. For the current identity cross-check, grant only the Application API permission to read users (commonly shown as `user.read` on Panel 1.x). Do not use a customer Client key in this field or grant broad panel-management permissions.
- Each customer must submit their own **Client API key** beginning with `ptlc_` in the private Discord `/link` modal. A `ptla_` key is not a substitute.
- If a customer Client key has an allowed-IP restriction, the Orinoco server's outbound public IP must be included. Otherwise the Panel may reject the request even when the key and username are correct.
- The administrator-configured Panel URL must be the HTTPS address used to access the Panel. Check for reverse-proxy redirects, an incorrect hostname/path, and TLS certificate problems. Orinoco deliberately does not follow API redirects.
- A credential's presence in Admin is not proof that the Panel accepts it. The definitive check occurs during `/link`, when Orinoco calls the Client account endpoint and then the Application user-identity endpoint. A failed check does not save the customer's key.
