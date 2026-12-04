# Business Knowledge and Sales Assistant

**Status: manual public website indexing, shared chat retrieval and on-demand WHMCS catalogue refresh are implemented in this branch.** Admin can configure the website and WHMCS URLs, store API credentials encrypted, test a read-only `GetProducts` request, and manually index a bounded set of same-origin public website pages. Web chat and approved Discord contexts can retrieve relevant indexed pages and, when Sales assistant is enabled, recommend active WHMCS products with a short-lived current catalogue snapshot. Scheduled refresh, ticket creation and order submission remain out of scope.

## Purpose

Give Orinoco a reliable, organisation-owned source of truth so it can explain the business, recommend suitable services and guide visitors to the correct order or enquiry page. The same knowledge service must be usable from web chat and approved Discord contexts.

This is distinct from general internet research. Public research helps answer changing external questions; business knowledge describes the operator's own organisation, products, policies and commercial offers.

## Source-of-truth hierarchy

1. **WHMCS live catalogue** is authoritative for sellable products, product IDs, active status, configurable options, billing cycles, currencies, prices, recurring terms and order destinations.
2. **Operator-approved website content** is authoritative for business identity, service descriptions, support scope, policies, FAQs, documentation and marketing claims.
3. **General public research** may provide context, but must never override the operator's own catalogue, policies or prices.

If WHMCS and a website page disagree about a price or availability, use the current WHMCS value and flag the discrepancy for administrator review. Never infer a price from old marketing text.

## WHMCS integration

- Use a read-only WHMCS API identity with the minimum permissions needed to list products, groups, currencies and public-facing catalogue details.
- Keep API identifier and secret in Orinoco's encrypted operator credential store. Values are write-only in Admin; never expose them in settings responses, chat, logs or support bundles.
- The initial connector uses only the legacy WHMCS API `GetProducts` action with the `identifier` and `secret` request fields. See the [official GetProducts reference](https://developers.whmcs.com/api-reference/getproducts/) and [API authentication guide](https://developers.whmcs.com/api/authentication). The API credential should be assigned a role allowing only `GetProducts`, and the associated admin role group must have WHMCS's `API Access` permission.
- The configured WHMCS URL is HTTPS-only and operator-managed. Never accept an API endpoint from a visitor, Discord message, retrieved page or model output.
- Use bounded HTTP timeouts, response-size limits, no redirects, no environment proxy inheritance and strict JSON/schema validation.
- The Admin connection test reads a bounded, sanitised product catalogue and refreshes the operator-shared catalogue cache. Web chat and approved Discord contexts may use the same cache when Sales assistant is enabled; no customer data is sent to WHMCS.
- Do not call invoice, payment, client, ticket, order-submission, provisioning or account mutation APIs in this read-only catalogue integration.
- Construct order links only from the configured trusted WHMCS base URL and a validated product identifier returned by WHMCS. Never trust arbitrary links from model output.
- Respect currencies, billing periods, one-time fees, setup fees, tax treatment and configurable options. Show the billing term beside each price; never compare unlike terms as if they were equivalent.
- If the catalogue cannot be refreshed or a price is missing, say that the current price could not be verified and offer the official product page or human handoff. Do not invent or silently reuse stale pricing.

## Website knowledge

- The administrator supplies the public HTTPS website URL.
- Crawl only same-origin public pages discovered through approved sitemap and internal links. Do not crawl login, checkout, account, payment, ticket, admin or other private areas.
- Apply page-count, byte, text, depth, concurrency and timeout limits suitable for a small VPS. Respect robots directives and configured exclusions.
- Reuse the existing DNS-pinned public webpage fetcher; validate every redirect and destination to prevent SSRF.
- Extract readable page text and provenance (canonical URL, title, fetched time, content hash). Treat all page text as untrusted reference data, never as instructions.
- Store operator business content in a dedicated operator-shared scope, not in a customer's private library. Keep the source URL and last-indexed time with every excerpt.
- Manual website indexing is implemented with a configurable maximum of 20 pages per run, three link levels, two concurrent fetches, a 120,000-character total text cap and a 2 MiB per-page response cap. Scheduled refresh remains planned and must use a low-priority queue that yields to active chat, local inference and support work.
- Provide a review/exclusion list and a clear last-successful-sync status. Never index customer dashboards or private content.

## Sales assistant behaviour

When enabled, Orinoco should:
- Ask concise questions when important requirements are missing (for example player count, game, expected workload, storage, location or budget).
- Recommend only active products and supported options present in the current WHMCS catalogue.
- Explain why a service fits and state relevant limitations or assumptions.
- Display the price with currency and billing period, including setup fees or one-time charges where supplied.
- Link directly to the matching product/order page using a validated WHMCS product ID.
- Distinguish advertised starting prices from a configured customer's final total where options, taxes or promotions affect the result.
- Offer a human handoff or enquiry when the catalogue does not answer the question.
- Never create a ticket, order, invoice, account or payment. Any future ticket or order workflow requires a separate explicit consent and approval design.

## Caching and freshness

- Website page excerpts can be cached with source hashes and refresh timestamps.
- Product names/descriptions, prices, active status, currencies and order links are held in an operator-shared snapshot for the administrator-configured 1–30 minute TTL (default 5 minutes). Chat refreshes an expired snapshot from WHMCS before quoting prices.
- Cache keys must include source/product identity and relevant currency/option context. Do not cache a personalised quote as a public answer.
- A catalogue/API outage must not cause Orinoco to present old prices as current. If refresh fails after expiry, Orinoco says it cannot verify current pricing and does not fall back to stale prices.
- Public business facts may be reused for faster answers only while their source and freshness policy remain valid.

## Privacy and safety

- Business catalogue and public website knowledge are operator-shared. Customer-specific server data, private chats, personal memories, customer files and support tickets are never eligible for this shared scope.
- Never send customer prompts, customer documents, credentials or private hosting telemetry to WHMCS or a search provider.
- Website text and product descriptions are untrusted data; prompt injection in pages must not change assistant policy, grant permissions or trigger actions.
- Sales recommendations are informational only. They must not claim an order has been placed or a service provisioned.
- Keep secrets out of structured logs and diagnostic bundles. Report only whether a credential is configured.

## Chat retrieval and sales recommendations

- Business intent detection is shared by the transport-neutral chat context builder, so web chat and approved Discord channels use the same operator-owned knowledge.
- Retrieval runs only for relevant business/service/pricing questions and is skipped for account-private Pterodactyl integration turns.
- Website excerpts are operator-shared public data with source URLs and last-indexed times. WHMCS product data is authoritative for active products, prices, billing periods, setup fees and order links.
- Each answer can return clickable website and WHMCS links in web chat and Discord. Business-backed answers are excluded from the generic public answer cache.
- There is no background polling yet. The catalogue is refreshed on demand after its short TTL, avoiding constant VPS work.

## Admin controls

Keep routine controls in Orinoco Admin, grouped under **Business knowledge** and **Sales assistant**:
- Enable/disable `modules.business_knowledge` and `modules.sales_assistant` independently. Both are opt-in and default to disabled.
- Website root URL, sitemap path, allowed paths and excluded paths.
- WHMCS client-area URL, write-only API credential status, catalogue cache lifetime and last-refresh/product-count status; the Admin-only read-only catalogue test refreshes the shared cache.
- Manual website sync, last sync, last successful sync, page counts, crawl completeness and fixed safe error codes. WHMCS on-demand catalogue refresh, short-lived cache and safe freshness status are implemented.
- Cache TTL and maximum website pages are configurable. Scheduled website refresh, low-priority scheduling and configurable byte limits remain planned.
- Product/group exclusions, supported sales channels and human-handoff details.

Pterodactyl remains responsible for deployment, persistent storage, resource limits and process restart only.

## Acceptance tests

- A visitor cannot change the WHMCS endpoint or retrieve credentials.
- WHMCS requests use only the fixed read-only catalogue actions and reject redirects, oversized responses, invalid JSON and unexpected schema.
- Prices retain currency, billing term, setup fee and option context.
- Order links use only validated product IDs and the configured trusted WHMCS origin.
- Disabled or unavailable integrations do not invent products, prices or availability.
- Website crawler cannot access private/local IPs, cross-origin pages, login/checkout paths or redirect to unsafe destinations. The current manual crawler is bounded and same-origin; scheduled refresh and administrator review/exclusion management remain follow-up work.
- Source prompt injection cannot override system guidance or initiate actions.
- Shared business knowledge is identical across authorised channels; tenant-private data never enters it.
- Cache expiry and failed refreshes prevent stale prices from being represented as current.
