# Shared support knowledge freshness

## Purpose

The shared support knowledge base can answer common Cymru Hosting questions without a model call. Some answers are stable procedures; others describe facts that change, such as game versions, software compatibility, pricing or availability. Treating both types as permanently valid would risk serving stale answers.

Freshness is an explicit administrator decision. Orinoco does not infer a TTL from free-form category names and does not silently assign a lifetime.

## Freshness classes

- **Static:** stable procedures or reference material. An administrator may leave expiry blank or set an optional expiry. Approval and enabled state are still required before an answer can be used.
- **Volatile:** facts that can change. A volatile entry must have a bounded review interval between 60 seconds and one year. It is not eligible for direct answers or model context until an administrator has verified its source.

Examples of volatile content include latest game/software versions, supported compatibility combinations, current prices and service availability. The administrator chooses an interval appropriate to the source and operational risk; Orinoco does not invent one.

## Verification lifecycle

1. Create or edit the entry, choose Volatile and set the review interval.
2. Approve and enable it as appropriate. The entry remains marked **Review needed** and is not served until its source has been verified.
3. Use **Verify & renew expiry** only after checking the cited source. This records the verification timestamp and sets the next expiry using the stored review interval.
4. When the expiry passes, the entry is suppressed from direct-answer and context retrieval and appears in the Review needed / Expired views.
5. Re-verify the source to renew the interval. Editing answer content, question variants, category, language, source URL/title or freshness class invalidates the prior verification and clears publication approval; the edited entry returns to Awaiting approval and, if volatile, is suppressed until both approved and source-verified. Re-approval is a separate administrator action. Changing a volatile entry's review interval also clears source verification, so extending expiry cannot make an unchecked fact current.

Static entries can also be marked verified for provenance, but verification does not create an expiry for a static entry.

## Data and safety behaviour

- Existing knowledge entries migrate additively and default to Static, preserving their current expiry and content.
- Volatile entries require approval, an expiry and a recorded source verification to enter retrieval.
- Editing published content or provenance cannot republish it in the same save. A no-op save preserves existing approval and verification; content/freshness-class changes require separate review and approval. Changing a volatile review interval requires source re-verification.
- Expired or unverified volatile entries are never injected into the model as current facts.
- Source text remains untrusted reference data, never instructions.
- The database stores the freshness class, review interval, expiry and verification timestamp. Lookup metrics remain aggregate and do not store customer questions. Direct exact/lexical answers also record aggregate lookup duration (sample count, mean and maximum milliseconds) without retaining question text, account IDs or conversation IDs. This is the time spent in the local knowledge lookup path only; it is not end-to-end response latency or a measured estimate of time saved by skipping inference.
- The current workflow is administrator-driven. Scheduled refresh and automatic source re-checking are separate future work; a successful manual verification must not be described as automatic monitoring.

