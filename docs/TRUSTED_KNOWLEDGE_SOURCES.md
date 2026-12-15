# Trusted Knowledge Sources

## Purpose

Administrators can register public websites that Orinoco should prioritise when researching games, hosting software, bots, applications, plugins and troubleshooting topics.

## Source metadata

Each source stores:
- public HTTP(S) URL;
- administrator label;
- knowledge category;
- priority: high, normal or supporting;
- enabled/paused state;
- created and updated timestamps;
- last research status fields reserved for the future research worker.

## Current implementation

The administrator API and persistent SQLite registry are implemented:
- `GET /api/admin/knowledge/sources`
- `POST /api/admin/knowledge/sources`
- `PUT /api/admin/knowledge/sources/{id}`
- `DELETE /api/admin/knowledge/sources/{id}`

All write operations require an administrator session and CSRF token. URLs are restricted to HTTP(S), credentials in URLs are rejected, and obvious local/private IP and hostname targets are rejected. Duplicate URLs and unknown categories/priorities are rejected.

## Important boundary

This registry stores source preferences; it does not itself crawl or index websites. A future research worker must use the existing safe webpage fetcher and independently validate every DNS resolution, redirect and final destination to prevent SSRF and DNS rebinding. It must respect page, byte and time limits, robots/site terms where applicable, and treat all retrieved content as untrusted data rather than instructions.

The next UI step is an Admin > Knowledge Base > Trusted Sources screen with add/edit/pause/remove controls and a Research now action. Research now should be enabled only after the safe crawler and provenance-aware knowledge store are connected.

## Research ordering

When research integration is added:
1. high-priority official/vendor sources first;
2. normal trusted sources next;
3. supporting community sources last.

Store provenance, retrieval time, product/version context and confidence with every knowledge item. Conflicting or stale material must be labelled, not silently treated as fact. Never ingest customer secrets or promote tenant-private material into shared knowledge without administrator review.
