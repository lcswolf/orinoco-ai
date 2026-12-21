# Verified Game Panel owner identity bridge

This document describes the first implementation slice for issue #469 and PR #471.

## Identity proof

A monitoring subscription is associated with an active Orinoco user ID. That ID is not assumed to be the Discord user ID or the Panel account ID.

Before resolving a Discord recipient, the bridge:

1. Loads the active Orinoco user's encrypted Game Panel Client API credential.
2. Requires its origin to exactly match the administrator-configured HTTPS Game Panel origin.
3. Decrypts the credential in memory and freshly calls the Panel Client API account endpoint.
4. Uses the numeric account ID returned by that live response—not a stored username—as the canonical Panel identity.
5. Looks up an explicitly linked Discord credential matching the exact Panel origin and account ID. The linked Discord guest account must still be active.
6. Decrypts the Discord credential in memory and independently calls the Panel account endpoint. Its account ID must exactly match the first credential's account ID.
7. Re-fetches the Discord credential's accessible server list and requires the exact requested server to appear once with `is_server_owner is True`.

The resolver returns only the Discord snowflake. It never returns either API token, never sends a message and never grants diagnostic consent.

## Fail-closed cases

No recipient is returned when:
- The Orinoco account or Panel credential is missing or inactive.
- The credential origin differs from the configured Panel origin.
- Either live Panel account verification fails.
- The two live Panel account IDs differ.
- No explicitly linked Discord account exists or the Discord identity is inactive.
- The requested server is absent, duplicated, inaccessible or not explicitly marked as owned.
- Any persistence, decryption or provider operation fails.

Usernames, display names, email addresses and internal Orinoco/Discord user IDs are not identity proof.

## Remaining integration gates

This resolver is a foundation, not the incident workflow. Before incident-triggered DMs are enabled, the monitoring publisher must call it immediately before delivery, recheck the incident/approval lease after network awaits, and suppress delivery on any failed check. The request must then require owner consent, with staff authorisation only as a separate additional grant. Collector actions must repeat the tenant/server/category/expiry/owner checks immediately before every read.

Enhanced collection remains disabled until those request and collector boundaries, bounded evidence retention and the seven-day automatic expiry/return-to-baseline path are implemented and tested.
