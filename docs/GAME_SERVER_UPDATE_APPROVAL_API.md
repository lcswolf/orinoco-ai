# Customer game-server update approval API

This slice exposes pending update proposals to the authenticated customer who owns them.

## Endpoints

- `GET /api/game-server-updates/approvals`: lists only the signed-in customer's pending `game_server.update` requests.
- `POST /api/game-server-updates/approvals/{approval_id}/decision`: records an explicit approve/decline decision for one pending request. Requires the session CSRF token in `X-CSRF-Token`.

The response is an allowlist of the proposal facts needed for customer review: game/software, installed and target versions, release and compatibility provenance, preservation scope, backup requirement, rollback plan and expected downtime.

## Safety boundary

Approval means consent to the exact immutable proposal only. It does not create or verify a backup, call the Game Panel, consume an approval, or execute an update. A future executor must re-resolve the strategy and repeat identity, ownership, provider permission, administrator policy, consent, evidence freshness and compatibility checks, then create and verify the required backup immediately before any mutation. Approval expiry and revocation remain governed by the shared approval store.

The API does not expose tenant/provider identifiers, credentials, raw intent JSON, or another customer's approvals.
