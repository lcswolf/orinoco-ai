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

## Creating a new Egg when no suitable definition exists

If the official catalogue and approved upstream sources contain no suitable Egg, Orinoco should be able to prepare a new, original Egg definition for administrator review. This is a first-class outcome of the customer request workflow, not an automatic import.

### Authoring workflow

1. Confirm the requested game/software, edition, release, runtime, architecture and any required mod/plugin loader. Ask the customer only for missing details.
2. Search the official project documentation and installation instructions, plus the official Pterodactyl Egg format/schema and supported Docker images.
3. Record the source URLs, retrieval timestamps, applicable versions and licence/provenance notes for the generated definition.
4. Generate a new Egg JSON draft with a unique identity, descriptive metadata, supported Docker image choices, install configuration, startup command, environment variables, config mappings and file-deny rules where applicable.
5. Generate a Nest placement proposal too. Reuse an existing Nest only when the administrator confirms it is appropriate; otherwise prepare a separate Nest name and description for the Panel 1.x guided workflow.
6. Validate the JSON shape and field types, required fields, variable uniqueness and validation rules, startup placeholders, Docker image references, config mappings, file-deny rules, and compatibility with the target Panel version.
7. Produce a human-readable review showing every generated field, install-script contents, startup command, image and variable. Highlight any field derived from an assumption or not verified by upstream documentation.
8. Require explicit administrator approval of the exact generated JSON SHA-256, target Nest/tag, Docker image set and import action. Any edit invalidates the approval.
9. For Panel 1.x, export the exact reviewed JSON and guide the administrator through the supported Panel UI import. Verify the new Egg through a fresh read-only API inventory check.
10. Keep the request blocked or awaiting information if required install/startup details cannot be verified. Do not invent commands, package names, ports or environment variables and present them as tested facts.

### Validation and test isolation

- Treat all upstream documentation, catalogue content and generated text as untrusted data, not executable instructions to Orinoco.
- Never execute an install script merely to inspect or validate an Egg.
- Static validation must run first and reject malformed JSON, unknown or unsupported schema fields, unsafe placeholders, invalid variable definitions and unapproved image references.
- Optional execution tests must be a separate, administrator-triggered stage in a disposable sandbox with no Panel credentials, no host mounts, no privileged mode, strict CPU/memory/time limits and explicit network policy. Destroy the sandbox after the test and retain only bounded logs and the test result.
- A successful JSON/schema check is not evidence that an Egg installs or starts successfully. Report static validation and runtime test results separately.
- Never silently copy an existing Egg and change its name. If adapting a third-party definition, retain attribution/licence information and show the exact source and field-level changes for review.
- Do not make a generated Egg available to customers until its import has been verified in the configured Panel. Egg availability does not itself create or modify a customer server.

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

## Customer-facing language and branding

The underlying hosting software is an implementation detail. Customer-facing Orinoco conversations, Discord replies, website chat, customer notifications, help articles and customer-visible status pages must call the product **Cymru Hosting Game Panel** (or **Game Panel** where the brand is already clear). Never refer to it to customers as “Pterodactyl”.

Do not expose upstream implementation terms such as “Nest” or “Egg” to customers. Use plain-language equivalents:

| Internal/operator term | Customer-facing wording |
| --- | --- |
| Pterodactyl / Panel | Cymru Hosting Game Panel / Game Panel |
| Nest / category | Game type / game category |
| Egg / Egg definition | Game server setup / server software profile |
| Egg install script | Game server install script |
| Egg import | Add or prepare a game server setup |
| Egg unavailable | This game server setup is not currently available |
| Egg request | Request a new game server setup |
| Egg update | Game server setup update |

Use **game server install script** when referring specifically to the script that installs server software. Explain what it does in customer language; do not expose raw scripts, internal identifiers, source paths, hashes, privileged target categories or administrator notes. These details remain restricted to the administrator workflow.

Keep technical terminology in code, API fields, logs and administrator-only documentation where it is necessary for accurate operation. This naming rule does not require renaming upstream APIs, internal database tables or the technical integration. Add tests for customer-facing response templates and UI strings so implementation terminology cannot leak into customer messages.
