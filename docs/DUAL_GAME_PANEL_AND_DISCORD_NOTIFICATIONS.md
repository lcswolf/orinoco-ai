# Dual Game Panel Compatibility and Migration Plan

_Status: design and source audit. No live Panel credentials, production host, Wings node or customer server was contacted._

## Decision

Orinoco should support both Pterodactyl and Pelican during the transition. Do not make Pelican a hard dependency and do not force a fleet-wide cutover. Existing Cymru Hosting installations remain supported while new installs and migration rehearsals can evaluate Pelican.

The customer-facing product name remains **Cymru Hosting Game Panel** or **Game Panel**. Provider names are implementation and administrator details.

## Customer interaction model (product requirement)

Orinoco is a conversational service layer for customers, not a second customer portal.

- **Discord:** the customer-facing assistant for support, diagnostics, notifications and explicitly approved server actions.
- **Cymru Hosting website:** an embedded chat widget for sales and support, with customer verification before account- or server-specific assistance.
- **Cymru Hosting Game Panel:** the only customer management UI. Use it when a task needs a visual interface or is not yet safely supported through conversation.
- **Orinoco admin UI:** private to authorised Cymru Hosting staff. It is not exposed as a customer dashboard, and customers do not receive separate Orinoco accounts or logins.

The goal is for customers to describe what they need in ordinary English or Welsh and have Orinoco guide or complete supported tasks conversationally. Do not send customers to a separate Orinoco portal, create a customer-facing Orinoco dashboard, or imply that every Game Panel operation is already available through chat. When a capability is missing, explain the limitation and direct the customer to the relevant Game Panel screen or Cymru Hosting support.

For every customer action, resolve the authenticated Discord/website identity to the correct Cymru Hosting customer and server, then re-check ownership and the exact provider permission at execution time. Never use operator credentials to bypass customer permissions. Mutating actions require a clear preview of the target server, exact change and impact, followed by explicit confirmation. Long-running jobs need durable progress and an audit trail.

## Current Orinoco baseline (verified in repository)

- `orinoco/hosting/pterodactyl.py` is a customer-scoped Client API adapter. It performs bounded server/resource reads and tightly allowlisted file reads.
- `orinoco/hosting/application_api.py` is a separate operator-owned Application API adapter. It verifies a user identity and reads the Panel 1.x Nest/Egg catalogue. It is not a customer troubleshooting bypass.
- The current catalogue implementation explicitly calls `/api/application/nests` and `/api/application/nests/{id}/eggs`. This is a Pterodactyl 1.x assumption and must not be reused as a generic provider contract.
- `docs/GAME_PANEL_API_CAPABILITY_AUDIT.md` documents the existing customer-scoped permissions and receive-only console collection as future work.
- PR #430 currently contains a version-family classifier and a signed maintenance-job protocol/watchdog foundation. The protocol identifiers are not implemented host operations; there is no deployed host agent or completed update/restore workflow.

## Provider-neutral architecture

Introduce a small internal provider contract for the operations Orinoco actually needs. Keep provider-specific HTTP, authentication, response parsing and capability detection inside separate adapters.

Initial contract should cover:
1. Provider/version identification and health/read-only preflight.
2. Customer identity and customer-owned server listing/status.
3. Server metadata and resource snapshots.
4. Permission-aware console/log snapshot (receive-only).
5. Customer-authorised backup listing/create/verify where documented and supported.
6. Administrator-only catalogue discovery using provider-specific semantics.
7. Explicit capability reporting so the UI can hide or disable unsupported actions.

Adapters:
- Pterodactyl 1.x (existing integration; preserve behaviour).
- Pterodactyl 2.x (separate verified compatibility implementation where needed).
- Pelican (separate adapter; do not assume every Pterodactyl endpoint or response is identical).

Never let a provider adapter silently fall back to another provider's endpoint. Unknown versions and unsupported capabilities fail closed. Keep customer Client API credentials separate from operator/admin credentials. Every customer action must re-check account linkage, server ownership and the exact required permission at execution time.

## Pelican compatibility notes

The official Pelican migration guide describes a supported migration path from Pterodactyl 1.11.4+ and says the migration retains core records such as users, servers, nodes, databases, backups, schedules, subusers and API keys. It also describes a database migration and a separate Wings migration on each node. This is a migration plan, not proof that Orinoco's current integration works unchanged against Pelican.

Pelican's documentation describes tags replacing the old Nest/Location concepts and notes that the old Nest/Location API endpoints are removed. Therefore:
- Do not map Pelican tags into fake Nest IDs.
- Replace the current Nest/Egg-only catalogue assumptions with a provider-neutral game/software catalogue model.
- Preserve original provider identifiers as opaque metadata only where required for traceability.
- Verify exact Pelican API routes, scopes, response schemas and pagination from the current official API reference before implementation.

Official references:
- https://pelican.dev/docs/guides/migrating-from-pterodactyl/
- https://pelican.dev/docs/
- https://pelican.dev/ (project and release information)

## Migration and coexistence safeguards

- Support a mixed fleet: each Panel installation has an explicit provider and detected version.
- Keep Panel and Wings version compatibility independent; check every node against the selected Panel release.
- Treat migration as a dedicated, side-by-side, database-aware operation—not a normal update.
- Take verified backups of the database, application files and configuration outside the application host's failure domain.
- Rehearse on a disposable clone with a disposable node before any production migration.
- Isolate the clone from customer traffic, outbound email, billing, webhooks, queues, scheduled tasks and live Discord notifications.
- Prove restore, including matching database/application/configuration versions, before approval.
- Do not run migration scripts, update Wings, create customer servers or execute game install scripts as part of discovery/catalogue import.
- No production migration is authorised by this design.

## Discord game announcements and server-admin update notifications

This is a separate customer-facing feature track and should not be coupled to a Panel migration.

### Community announcements
- Admin configures each Discord guild/channel, language, announcement categories and whether posts require approval.
- Sources must be trusted and attributable (official game release feeds/APIs or curated admin entries); record source URL, version, release date and checked time.
- Deduplicate by game, release/version and source; avoid repost loops and stale announcements.
- Support a preview/approval queue and a test-channel mode.
- Post concise release notes with a link to the official source. Never claim an update is available based only on an unverified server log.
- Respect Discord rate limits, per-guild configuration and channel permissions.

### Opt-in server-admin DMs
- A server owner/admin must explicitly link/verify their Discord identity and opt in to notifications for a specific server.
- Notify only when a trusted source indicates a relevant update, or when a supported maintenance window is approaching.
- DM contains the server label, current detected version (with confidence/source), available target version, compatibility notes and estimated impact where known.
- Provide clear actions: view details, schedule/remind me, create/verify a backup, and proceed to update.
- A DM button must not itself perform a disruptive update. Backup must complete and verify first; the admin must explicitly confirm the update after reviewing the target/version and maintenance impact.
- If the provider/API does not support safe backup or update for that game/server, explain the limitation and link to the approved manual workflow.
- Handle DMs disabled, blocked bot, revoked server access, unlinked Discord accounts and changed ownership gracefully; do not expose server details in public channels.
- Rate-limit notifications, batch noisy release bursts, support quiet hours and per-server opt-out, and audit all approval/action outcomes.

## Acceptance tests

### Provider compatibility
- Pterodactyl 1.x behaviour remains unchanged under contract tests.
- Pelican uses only verified Pelican endpoints and schemas; no Nest/Location endpoint calls.
- Pterodactyl 2.x is tested independently rather than inferred from Pelican support.
- Wrong-provider credentials, unsupported versions, missing scopes, rate limits, malformed payloads and redirects fail closed.
- Customer A cannot enumerate or operate Customer B's servers.
- Operator credentials never enter customer-facing request paths.

### Migration
- Clone, preflight, backup integrity, migration, per-node Wings compatibility, post-migration checks and full restore are rehearsed.
- Failure at each stage leaves a clear state and recovery path.
- Production actions require explicit admin approval and an audit record.

### Discord
- No duplicate or unsupported release announcements.
- Guild/channel permissions and rate limits are respected.
- Only verified, opted-in server admins receive server-specific DMs.
- Backup is verified before update confirmation is offered.
- No update occurs from a notification click alone; confirmation is explicit and bound to server, provider, current version, target version and expiry.
- DM failure never causes a public fallback containing private server details.

## Open questions before implementation

- Which Pelican API routes and permission scopes cover the exact catalogue, server, backup and node diagnostic operations Orinoco needs?
- Which Cymru Hosting billing integration, themes, plugins and customisations are currently installed, and are they supported by Pelican?
- Which game release sources are approved for announcements, and which games should be in the first release?
- Which server update mechanisms are safe and officially supported per game? Many games require custom update commands or downtime and cannot be updated generically.
- Should community announcements be auto-published for trusted sources or always require admin approval initially?

## Source status

Repository statements above are based on the inspected PR #430 head and current source/docs. Pelican migration/product notes are based on the official Pelican documentation linked above. Feature requirements and acceptance criteria are proposed design, not implemented functionality.
