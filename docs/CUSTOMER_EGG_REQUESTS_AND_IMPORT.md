# Customer server-type requests and administrator-approved Egg imports

**Status:** implementation requirements for the next Egg Manager slice. This document does not enable Panel writes or change an installed server.

## Goal

A customer should be able to ask Orinoco for a game or server software that is not currently available in Cymru Hosting's Pterodactyl catalogue. Orinoco should turn that request into a traceable administrator workflow, not leave the customer to identify a Nest, repository, JSON file or Panel import procedure.

The end-to-end outcome is:

1. Understand the requested game/software and edition (for example Java vs Bedrock), plus any essential version or runtime requirement.
2. Search the cached official Pterodactyl Egg catalogue and trusted upstream documentation.
3. Check the configured Panel's installed Nests and Eggs to avoid duplicates. Name-only matches are hints, never proof of identity.
4. Prepare a candidate Egg definition and a target placement plan.
5. Ask an administrator to approve the exact source, SHA-256, Egg definition version, target Nest/tag and any proposed new category.
6. Complete the Panel-specific import workflow and verify the Egg appears in the Panel before telling the customer it is available.
7. Keep the customer's original request linked to the outcome and notify them only after verification.

## Customer request intake

- Available from the authenticated hosting-support conversation and supported Discord support flow.
- Ask only for information that is missing: game/software name, edition, required release/runtime, and whether a specific mod/plugin/loader is required.
- Do not ask customers for Panel credentials or administrator details.
- Create a durable request with an opaque ID, requester account ID, requested software/edition/version, short sanitized description, timestamps and status.
- Prevent duplicate open requests for the same normalized software/edition/version while allowing an administrator to link a duplicate to an existing request.
- Customer can view the request status and add clarification; they cannot approve imports or select privileged Panel targets.
- Do not expose other customers' requests or administrator notes.

## Administrator workflow

The Egg Manager should have a dedicated **Server type requests** queue.

Each request should show:
- Customer request and requested game/edition/version.
- Existing Panel Nests/Eggs and possible matches.
- Official catalogue candidates, upstream repository and file path.
- Downloaded definition version, local SHA-256 and a field-level change summary.
- Proposed target Nest for Panel 1.x, or tag(s) for Panel 2.x.
- Whether the target category already exists or a new category is proposed.
- Clear status: needs information, candidate found, awaiting approval, ready for import, import pending verification, available, declined, or blocked by Panel capability.

Administrator approval must bind to the exact candidate ID, exact definition SHA-256, exact target Nest/tag and exact action. If any of those change after approval, invalidate the approval and require a fresh review.

## Panel 1.x behaviour (including the current 1.13.x deployment)

The 1.x Application API exposes read-only Nest/Egg listing endpoints. It does not expose public Application API write endpoints for creating Nests or importing Eggs. The Panel's supported administrative workflow is:

1. If the correct Nest exists, select that Nest.
2. If it does not exist, prepare a proposed Nest name and description; an administrator creates it in Admin → Nests → Create New.
3. Export the exact previously validated Egg JSON with its SHA-256.
4. An administrator imports it through Admin → Nests → Import Egg and selects the approved Nest.
5. Orinoco performs a fresh read-only Nest/Egg inventory check and verifies that the imported Egg is present in the intended Nest before marking the request available.

The UI must make the manual step explicit and keep the request in **import pending verification** until the read-only check confirms success. A generated download or a click on an export link is not proof of import.

Do not use undocumented endpoints, direct database writes, browser-session scraping, stored Panel administrator passwords, or SSH/Artisan commands as a substitute for a supported API. Never restart Wings or a node for an Egg import on Panel 1.x.

## Panel 2.x capability

Panel 2.x changes the data model: Nests are replaced by tags and the API surface is different. The current official documentation describes a separate Admin API for managing Eggs and tags. Implement this as a separate, version-detected adapter only after verifying the exact supported write endpoints, permission model, request schema and response semantics against the target Panel version.

- Never send 1.x Nest requests to a 2.x Panel.
- Never infer that a 2.x Admin API endpoint exists from an Application API endpoint.
- Require an explicit administrator confirmation immediately before a write.
- Use idempotency or a read-before-write reconciliation strategy where the API supports it.
- Re-read the created Egg/tag after the write and verify exact identity.
- Keep all writes disabled when Panel version/capability detection is uncertain.

## Safety and integrity

- Only use catalogue entries from the official cached feed or an administrator-approved trusted source.
- Bind each download to the catalogue's exact repository and file path; HTTPS only, no redirects, bounded size and strict JSON/schema validation.
- Calculate a local SHA-256. The upstream catalogue hash is metadata, not a trust proof.
- Review sensitive fields including install scripts, startup commands, Docker images, variables, config, features and file deny-lists.
- Never execute an Egg install script during review.
- Never overwrite an installed Egg as part of a new-server request. Updates to existing Eggs are a separate, higher-risk workflow with impact analysis and explicit approval.
- Never create a customer server as a side effect of importing an Egg. Server provisioning remains a separate customer order/approval flow.
- Never modify, reinstall, restart or migrate existing customer servers as part of adding an Egg.
- Audit requester, administrator decision, candidate, definition hash, target, Panel capability, import verification and timestamps. Do not log API keys or raw secrets.

## Acceptance tests

- Customer requests are isolated by account; unauthenticated or cross-account reads are denied.
- Duplicate requests are linked rather than silently multiplied.
- Untrusted catalogue text cannot inject HTML, Discord mentions or admin instructions.
- A name-only Egg match is never treated as verified identity.
- Approval becomes invalid if candidate, SHA-256, target Nest/tag or action changes.
- Panel 1.x plan requires an existing Nest or an explicitly approved new-Nest draft and produces an exact validated JSON export; no write request is sent to the Panel.
- Panel 1.x import is marked complete only after a fresh GET confirms the exact Egg under the approved Nest.
- Panel 2.x writes are impossible when version detection or documented capability checks fail.
- Importing an Egg never provisions or changes a customer server.
- Opt-out, request cancellation, failed validation, missing permissions and upstream unavailability all fail closed without Panel writes.

## Rollout

1. Customer request intake and durable admin queue.
2. Candidate search, installed inventory comparison and exact import plan.
3. Panel 1.x export-and-guided-import with read-only verification.
4. Separate Panel 2.x Admin API adapter after endpoint and permission tests.
5. Only then consider optional administrator-approved automation for supported Panel versions.

The feature remains disabled until the request queue, tenant isolation, approval binding and Panel-version-specific tests pass.
