# Discord community staff access

**Status: partially implemented groundwork — not a customer-ready staff administration feature.** Current draft PR [#384](https://github.com/lcswolf/orinoco-ai/pull/384) carries the mainline implementation of explicit grant storage, Admin grant/revoke/audit controls, fail-closed policy evaluation and read-only `/staff_servers` discovery. Delegated grants remain disabled until grantor-authority enforcement exists; staff support/status workflows, general privileged-interaction enforcement and disposable staging acceptance remain outstanding. This document records the broader target design tracked by issue [#369](https://github.com/lcswolf/orinoco-ai/issues/369).

## Goal

The target is to let an explicitly authorised Discord community moderator or staff member request help from Orinoco and, later, administer only the exact game server(s) they have been granted, without requiring that person to own or link a personal Cymru Hosting Game Panel account. The current implementation is limited to grant management and read-only server discovery; it does not yet provide staff support workflows or server administration.

This is distinct from ordinary customer self-service. A staff grant is an Orinoco authorisation record; it is not a Game Panel login, credential, or general customer account.

## Identity and trust

- Identify a Discord principal by immutable Discord user ID. Usernames, display names, nicknames and tags are presentation metadata only.
- A Discord guild role, guild ownership, server membership or invitation is never sufficient proof of hosting authority.
- An installation owner or appropriately authorised administrator grants access through Orinoco's Admin Panel. Delegation is allowed only when the grantor has an explicit delegation capability and cannot exceed their own authority.
- Discord guild ownership does not determine ownership of the hosted server and cannot override Orinoco's customer/resource ownership rules.
- Every grant is scoped to the correct customer/tenant and exact Game Panel server resource. The staff member's personal Game Panel account is optional and is not used as the authorisation source.

## Access scopes

The Admin Panel should make the intended scope explicit:

1. **All authorised servers:** only when an installation owner/authorised administrator explicitly grants this scope, and only within the organisation/customer boundary assigned to that grant.
2. **Selected servers:** an allowlist of exact server resource IDs selected in the Admin Panel.
3. **Delegated servers (planned, disabled):** exact server resources delegated by a grantor with sufficient authority. This scope is currently rejected by both the Admin API and persistence layer until grantor-authority enforcement is implemented.

An empty selected-server list grants no access. Staff cannot widen their own scope, cross customer boundaries, or grant all-server access unless that capability has itself been explicitly delegated. Scope narrowing and revocation must take effect immediately.

## No personal Game Panel account required

Orinoco should use its own securely stored, least-privilege Game Panel integration to retrieve permitted server information and perform only the operations allowed by policy. Do not ask community staff to share credentials, borrow another person's account, or impersonate a customer.

The integration must resolve the exact authorised customer and server from the grant and verify the relationship immediately before each operation. If the relationship cannot be established or the integration is unavailable, fail closed.

## Support requests and privacy

An authorised Discord-only staff member should be able to ask Orinoco for help with a granted server without linking a Game Panel account. Orinoco may use only the diagnostics and context permitted by the grant and customer policy.

- Keep customer-specific server details in an approved private support surface; never disclose them to an unrelated guild channel.
- Support and diagnostic access is read-only by default.
- Attribute any support ticket/escalation to the correct customer and exact server, while recording the Discord staff member as the requesting actor.
- Do not silently create or infer a customer identity from a Discord nickname or guild role.
- Respect customer consent, diagnostic data minimisation, retention and support-upload controls.

## Operational actions

Read-only status and support capabilities must be separate from state-changing capabilities. Start, stop, restart, configuration changes and other mutations require the central permissions/approval engine tracked in [#63](https://github.com/lcswolf/orinoco-ai/issues/63), including fresh authorisation and resource ownership checks immediately before execution. A Discord staff grant alone must not bypass customer consent or required one-time approval.

The model may explain or recommend an action; it cannot authorise or execute one. Every privileged action must be checked server-side regardless of whether it originated from a slash command, modal, button, context menu or follow-up interaction.

## Admin Panel and audit requirements

The Admin Panel should show, at minimum:

- Discord user ID and display metadata;
- role and granted capabilities;
- all/selected/delegated server scope and customer boundary;
- grantor, creation time, optional expiry, reason and current status;
- optional Game Panel account linkage as informational metadata, never as a prerequisite;
- revocation and scope-change controls for authorised administrators.

Audit grant creation, delegation, modification, expiry, revocation, support requests and privileged action outcomes. Record actor, grantor, recipient, tenant, exact resource, capability, guild context, timestamp and outcome. Never log API keys, tokens, prompts or raw customer payloads.

## Required tests and staging

- Discord-only staff with a valid grant can request support without a personal Game Panel account.
- The same staff member cannot see an ungranted server or another customer's resources.
- All-server scope works only after an explicit authorised grant.
- Selected-server scope permits only exact selected resource IDs; empty selection denies.
- Delegation cannot exceed the grantor's authority.
- Guild-owner mismatch neither grants nor blocks a valid Orinoco grant.
- Expired, revoked or narrowed grants are denied immediately, including already-open modals and delayed button interactions.
- A missing or changed customer/server relationship fails closed.
- Support requests use the correct customer/server attribution and obey privacy/consent policy.
- State-changing actions remain denied without the required central policy decision and customer approval.
- Audit records contain sufficient attribution without secrets or customer prompts.

Live acceptance must use disposable Discord guilds, test identities and disposable Game Panel servers. Do not test against customer production servers. The feature is not complete until code, tests, Admin Panel documentation, operator instructions and staging evidence are reviewed together.
