# Customer game-server update review

The signed-in customer workspace includes a **Server updates** section for reviewing pending game-server update proposals.

## Customer review

Each pending proposal displays the game and software, installed and target versions, compatibility assessment, preservation scope, backup requirement, rollback details, expected downtime, decision expiry and available release/compatibility evidence links.

Customers can explicitly approve or decline a proposal. The browser asks for confirmation before either decision and sends the decision to the owner-scoped API with the session CSRF token. Proposal values are rendered as text, not interpreted as HTML. Evidence links are accepted only for HTTP(S) URLs and open in a separate tab with opener isolation.

## Safety boundary

Approval records consent to the exact saved proposal only. The UI does not create or verify backups, contact the Game Panel, consume approval for execution, or start an update. Declining records the customer's decision and makes no server changes.

A future execution stage must independently revalidate the exact proposal, customer ownership, current administrator policy, customer consent, provider permissions, strategy review state, compatibility and evidence freshness. It must create and verify the required backup immediately before any mutation and must have a verified rollback path. An approval alone is never an execution capability.

## Manual acceptance checklist

Use a disposable staging account and synthetic update proposal. Do not test against a live customer server.

- [ ] Signed-out visitors do not see the Server updates navigation item.
- [ ] A signed-in customer sees Server updates and can open the review screen.
- [ ] A customer with no pending proposals sees the empty state.
- [ ] A customer sees only their own pending game-server update proposals.
- [ ] The proposal shows version, compatibility, preservation, backup, rollback and downtime details.
- [ ] Release and compatibility links open only when they are valid HTTP(S) URLs.
- [ ] Approve and decline each require explicit browser confirmation.
- [ ] Missing/invalid CSRF tokens are rejected by the API.
- [ ] A successful decision removes the pending proposal after refresh and reports that no update was started.
- [ ] Another customer's approval identifier cannot be viewed or decided.
- [ ] Expired and already-decided proposals cannot be decided again.
- [ ] Signing out returns the workspace to the chat view and hides customer review navigation.
- [ ] Changing or signing out of an account immediately clears proposal cards, feedback and the pending-count badge from the previous account.
- [ ] If a proposal-list request is delayed during sign-out, its response does not repopulate the signed-out workspace.
- [ ] If customer A signs out and customer B signs in before A's delayed response arrives, no proposal or error from A is shown to B.
- [ ] If a decision request is in flight during an account change, its late response does not change the next account's feedback or proposal list.

## Automated validation

The pull request CI checks frontend JavaScript syntax, Python tests and the container build/service smoke test. The manual checklist remains a staging acceptance task; CI success does not substitute for real browser or Game Panel validation.
