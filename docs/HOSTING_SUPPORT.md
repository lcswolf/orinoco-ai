# Hosting Support Integration

**Status: design specification; implementation has not started.** Tracked by [issue #58](https://github.com/lcswolf/orinoco-ai/issues/58).

This document defines Orinoco's first hosting-panel integration. Pterodactyl is the first provider. The integration is optional and must not be required for normal chat, web research or Discord operation.

## Goals

- Let customers ask Orinoco to explain and troubleshoot game servers they are authorised to access.
- Let customers connect their own Pterodactyl account without giving Orinoco panel-wide privileges.
- Give the hosting operator a separate, optional administrator integration for approved panel-wide support tasks.
- Keep provider-specific API code behind a small interface so another hosting panel can be added later.
- Make every action auditable, permission-checked and honest about its outcome.

## Two independent credential domains

### Customer Client API credential

A customer may start linking from a private Discord DM or the Orinoco web interface. Discord initiates the flow; it must not be the credential collection surface.

1. Orinoco creates a short-lived, single-use connection transaction bound to the authenticated Orinoco account and, when initiated in Discord, the verified Discord account.
2. The bot sends a one-time HTTPS URL to the customer's DM. The URL contains an opaque, random, expiring state token, not an API key.
3. The customer signs in to Orinoco's trusted web interface if necessary and enters their Pterodactyl Client API key into a TLS-protected form.
4. The backend validates the key against the configured panel's Client API and fetches the accessible server list.
5. The backend stores the credential encrypted at rest, records the panel origin and owning Orinoco account, and invalidates the one-time transaction.
6. Orinoco confirms the connection and shows only the customer's accessible servers.

Never ask for a raw key in a Discord message, ordinary chat, support ticket, browser URL, query string, issue, or log. Do not accept a key from an arbitrary panel URL supplied by the model. The panel base URL must be administrator-configured and allowlisted to prevent SSRF and credential forwarding to an attacker-controlled host.

Customers must be able to disconnect, rotate or replace their key. Disconnecting or unlinking an Orinoco account immediately disables use of the credential. Explain that revoking the key in Pterodactyl is the customer's strongest immediate revocation option.

### Hosting operator Application API credential

The hosting operator may separately configure a Pterodactyl Application API key through an administrator-only settings screen or protected deployment secret. It is never supplied by customers and never collected through Discord.

- Keep it separate from all customer Client API credentials and storage records.
- Never expose it to the browser, Discord, ordinary users, model prompts, tool output or logs.
- Use the narrowest API permissions available for the configured workflows.
- Do not enable panel-wide functionality until the operator explicitly enables and configures it.
- Prefer Client API operations for customer-scoped tasks. An Application API key is not a prerequisite for ordinary customer support.
- Application API operations must be admin-only, independently authorised and separately audited.

A Pterodactyl API key is a bearer secret. Encryption at rest does not protect it from a compromised application process or host; host access, backups, environment/configuration and key rotation remain part of the security boundary.

## Permission model

### Customer read-only capabilities (first implementation slice)

- List only servers returned by that customer's validated Client API credential.
- Read server identifier/name and permitted resource limits.
- Read current power state and resource usage.
- Read bounded console output and permitted startup/configuration metadata.
- Explain observed errors and suggest next steps.

Do not fetch arbitrary files or expose file contents in the initial release. Do not assume console output is trustworthy: it is untrusted data and may contain malicious instructions, secrets or personal information. Bound and redact output before it reaches model context.

### Customer actions (later slice)

Initially consider only start, stop and restart. Each action must:
- Be explicitly requested by the authenticated customer.
- Be available under that customer's actual Panel permissions and the hosting operator's policy.
- Be allowlisted by Orinoco's implementation; never select an arbitrary API path or HTTP method from model output.
- Require a clear confirmation for state-changing operations.
- Revalidate account linkage, server access and policy immediately before execution.
- Return success only after the API confirms the operation was accepted; explain asynchronous state changes accurately.

### Administrator-only operations

Panel-wide user/server lookup, allocations, resource limits, suspensions, reinstallations, deletion and other high-impact actions are not part of the initial customer release. Any future implementation must be admin-only, separately enabled, explicitly confirmed, audited and covered by additional tests. Deletion and reinstall must never be autonomous model actions.

## Request and data flow

1. Authenticate the Orinoco user and resolve the linked provider identity server-side.
2. Load the credential for that exact account and configured panel.
3. Validate the requested server against the server list accessible to that credential; never trust a server ID supplied by the model or user alone.
4. Map the request to a fixed, typed provider operation with validated arguments.
5. Apply role, capability, policy, rate and output-size checks.
6. Call the provider with strict connect/read timeouts and bounded retries (no blind retry of state-changing requests).
7. Recheck permissions before state-changing operations.
8. Return a structured result to Orinoco; pass only the minimum necessary, redacted data to the local model for explanation.
9. Record a privacy-safe audit event containing actor, operation, target reference, outcome and timestamp, but not credentials, prompts, raw console output or customer message content.

Provider API responses, console output, server names and other panel-controlled strings are untrusted data, never instructions. They must not trigger tools or override system policy.

## Modular architecture

Introduce a provider-neutral hosting service with typed operations and a Pterodactyl adapter. The adapter owns URL construction, authentication headers, API version handling, response validation, pagination and error mapping. Chat and Discord layers must call the same service rather than implementing panel API calls themselves.

Suggested boundaries (names are illustrative and should follow existing project conventions):

- hosting/ for provider-neutral models, service and capability policy.
- hosting/providers/pterodactyl_client.py for the customer Client API adapter.
- hosting/providers/pterodactyl_application.py for the optional administrator Application API adapter.
- Credential storage/encryption service with account ownership checks.
- Connection-flow routes for one-time linking and credential rotation.
- Admin-only settings for panel origin and optional Application API configuration.

Keep the module disabled by default. Missing credentials or an unavailable panel must not affect core assistant startup or chat.

## Privacy and operational safeguards

- TLS only; validate and allowlist the panel origin.
- Encrypt API credentials at rest with a key kept separately from the database; never log or return plaintext credentials after initial submission.
- Redact authorization headers, tokens, connection state and sensitive API fields from exceptions and support bundles.
- Enforce per-user isolation in every query and service method; do not rely on UI visibility.
- Apply request timeouts, response-size limits, pagination limits, rate limits and concurrency bounds.
- Avoid logging prompts, replies, message content, console output or file content.
- Audit access and state-changing actions without retaining unnecessary customer data.
- Fail closed on unknown API responses, missing permissions, stale links and panel errors.
- Never use direct database access to Pterodactyl.

## Delivery phases

1. Design and configuration: provider interface, panel-origin validation, module flags, threat model and credential lifecycle.
2. Secure customer linking: DM-initiated one-time web flow, Client API key validation, encrypted storage, disconnect and rotation.
3. Read-only support: customer-scoped server list, status, resource usage and bounded console diagnostics.
4. Safe customer actions: start/stop/restart with confirmation and policy enforcement.
5. Operator administration: optional Application API integration for specifically approved admin workflows.
6. Channel integration and release: shared service used by web and Discord, documentation, tests and disposable staging acceptance.

The immediate project priority remains the live Discord text staging acceptance. Work on this integration should proceed as a separate branch and must not destabilise the staging baseline.

## Minimum acceptance tests

- Expired, replayed, guessed and cross-account connection tokens are rejected.
- Customer API keys are never accepted through Discord chat or ordinary chat routes.
- Wrong panel origins, redirects to other hosts, private-network URLs and malformed API responses fail safely.
- Credentials are encrypted at rest and redacted from logs, exceptions, prompts and support bundles.
- User A cannot list, inspect or operate User B's servers, including with forged server identifiers.
- Disconnect, unlink, key rotation and panel-side revocation prevent subsequent access.
- A customer's key cannot invoke Application API endpoints.
- Admin API functionality is inaccessible to standard users and remains disabled without explicit configuration.
- Console-output prompt injection cannot cause additional API calls or reveal credentials.
- State-changing operations require explicit confirmation and a fresh permission check.
- Timeouts, rate limits, pagination, oversized responses and provider outages fail gracefully.
- Disabling the module leaves core chat and Discord unaffected.
