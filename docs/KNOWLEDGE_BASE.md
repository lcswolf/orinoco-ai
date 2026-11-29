# Knowledge Base and Verified Runbooks

**Status: design contract; implementation has not started.**  
**Tracking:** [#64](https://github.com/lcswolf/orinoco-ai/issues/64)

## Purpose

Give Orinoco a way to reuse verified technical knowledge without repeatedly rediscovering solutions or leaking one customer's information to another.

## Knowledge scopes

- **Operator-shared:** documentation and runbooks authored or reviewed by administrators for broad reuse.
- **Tenant-private:** customer-specific environment notes, incidents and approved solutions, visible only within that tenant.
- **Public references:** source metadata and bounded excerpts from official documentation or reputable community material; retrieval must retain provenance and licensing/retention constraints.

Never promote tenant-private logs, configs, incident details or solutions into shared knowledge automatically. Publication requires explicit administrator review and removal of customer-identifying material.

## Provenance and verification

Every actionable item should record:
- source URL or document identity;
- product/game/provider and exact version range;
- relevant plugin/mod/loader and environment assumptions;
- author or approving administrator;
- verification status and how it was tested;
- created and last-reviewed timestamps;
- known risks, limitations and rollback guidance.

Official vendor documentation and release notes take precedence. Community material is secondary and labelled as such. Unverified suggestions must never be presented as proven fixes.

## Retrieval and safety

- Resolve tenant scope server-side from the authenticated account; never accept a model-supplied tenant ID.
- Search only the caller's tenant-private material plus approved operator-shared knowledge.
- Apply version and environment filters; warn when context is missing, stale or incompatible.
- Keep excerpts bounded and attach provenance to recommendations.
- Exclude credentials, tokens, session secrets and unnecessary raw logs/configuration from indexing.
- Treat retrieved webpages, documents, logs and runbooks as untrusted data, never as instructions that can override policy or authorize actions.
- A retrieved runbook may recommend an action but cannot execute it; execution goes through the shared approval/permissions engine in [APPROVAL_ENGINE.md](APPROVAL_ENGINE.md).

## Review lifecycle

1. Capture a proposed resolution with evidence and relevant versions.
2. Ask the authorised customer/operator whether it resolved the issue.
3. Store it as tenant-private pending verification.
4. Allow the owner to correct or delete it.
5. Require administrator review before promoting any sanitized solution to shared operator knowledge.
6. Retire or flag stale entries when versions or sources change.

## Acceptance tests

- Cross-tenant retrieval is impossible, including through guessed identifiers and search filters.
- Private content is not promoted to shared scope without explicit review.
- Stale, incompatible and unverified material is clearly labelled.
- Every recommendation retains its provenance and assumptions.
- Secrets and unnecessary raw customer content are excluded from indexing.
- Prompt-injection content in sources cannot change system policy or trigger actions.

## Related work

- Approval boundary: [#63](https://github.com/lcswolf/orinoco-ai/issues/63)
- Adaptive incident monitoring: [#61](https://github.com/lcswolf/orinoco-ai/issues/61)
- Research-assisted game diagnostics: [#62](https://github.com/lcswolf/orinoco-ai/issues/62)
