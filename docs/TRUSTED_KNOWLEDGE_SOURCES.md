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

The administrator API, persistent SQLite registry and dashboard controls are implemented:
- `GET /api/admin/knowledge/sources`
- `POST /api/admin/knowledge/sources`
- `PUT /api/admin/knowledge/sources/{id}`
- `DELETE /api/admin/knowledge/sources/{id}`

All write operations require an administrator session and CSRF token. URLs are restricted to HTTP(S), credentials in URLs are rejected, and obvious local/private IP and hostname targets are rejected. Duplicate URLs and unknown categories/priorities are rejected.

## Important boundary

The administrator can use **Research now** on an enabled source. Research now fetches the configured page, checks `robots.txt` and the conventional `sitemap.xml`, follows a bounded number of same-origin sitemap files, then crawls discovered same-origin links breadth-first. The default page budget is 100, configurable per request from 1 to 250; sitemap fetches are separately capped at five. The response reports the page limit, pages fetched/stored/failed, remaining queued pages, sitemap count and a bounded list of failures. Every page retains its exact URL, fetch timestamp and SHA-256 content digest. Cross-origin links are ignored. Page text is stored as reference material only; it is not executed, summarised into claims, or automatically promoted into a model prompt. The fetcher independently validates DNS resolutions and redirects, restricts ports, and enforces per-page byte and time limits. Sitemap and page contents are untrusted input; no scripts, downloads or page-provided instructions are executed. This is bounded indexing, not a complete mirror of a large wiki; raise the page budget or add more targeted source URLs when necessary.

The next step is a version-aware retrieval layer that can select stored pages by workload/category, freshness and source priority, and show citations in customer answers. Periodic refresh and stale-source notifications remain planned.

## Research ordering

When research integration is added:
1. high-priority official/vendor sources first;
2. normal trusted sources next;
3. supporting community sources last.

Store provenance, retrieval time, product/version context and confidence with every knowledge item. Conflicting or stale material must be labelled, not silently treated as fact. Never ingest customer secrets or promote tenant-private material into shared knowledge without administrator review.


## Product and version applicability

Each trusted source can optionally be tagged with a product/workload name and an exact version. Leave either field blank only for documentation that genuinely applies across products or versions. The admin form displays this scope alongside category and priority.

Retrieval detects supported product names and version strings in the question. It prefers matching product/version sources and permits explicitly global sources as fallbacks; product-specific sources are excluded from unrelated questions. If a version is not specified, version-specific sources are excluded. This is deliberately conservative: unsupported product aliases or ambiguous version wording may result in no scoped reference being selected rather than mixing incompatible documentation. The product detector should be expanded only alongside tests for each supported workload.


## GitHub repositories and Pterodactyl Egg scope

The administrator registry now supports two source labels: website/documentation and GitHub repository. GitHub entries must use a public `github.com` URL. Each source can optionally be scoped by:
- exact Pterodactyl Egg UUID/identifier;
- Egg name;
- Egg author/maintainer;
- product/workload and version (as above).

Exact Egg identifiers are the strongest intended match. Name and author are supporting metadata, not proof that two Eggs behave identically. Existing sources are migrated additively and default to website type with no Egg restriction.

The Research now action recognises GitHub repository sources and uses a read-only repository-document provider. It first requests repository metadata from the fixed GitHub API host to discover the default branch, resolves that branch to an immutable commit SHA, then checks a small allowlist of conventional documentation paths (README variants, selected `docs/` guides and `CHANGELOG.md`) through `raw.githubusercontent.com`. The number of successfully fetched documents is bounded by the administrator's page budget (1–250); missing conventional files are skipped. Each stored page retains a browser permalink pinned to that commit and the local content SHA-256. This first provider does not enumerate the full repository tree, follow arbitrary links, inspect source code, read release assets, or support administrator-selected branch/path scopes yet. Those are follow-up improvements.

The GitHub provider uses the existing DNS-pinned public fetcher, fixed API/raw hosts, standard HTTPS ports, response-size and time limits. Repository URLs must identify exactly one public `owner/repository`. Repository documents are untrusted reference material. Never execute repository code, workflows, build steps or Egg install scripts as part of source research. This provider does not inspect Egg install scripts or automatically select a repository using live server Egg metadata. Before any update strategy is recommended, the separate Egg inspection and evidence checks described in issue #273 must be implemented.


## Conservative Egg-aware retrieval

The knowledge cache now accepts a verified Egg identity when selecting references. With no Egg identity, only globally scoped sources are eligible; Egg-scoped sources are excluded. With an identity, eligible sources are global sources, exact Egg identifier matches, and conservative Egg-name matches (a configured maintainer must also match). Exact Egg identifiers rank ahead of name matches, then normal source priority and product/version scoping apply.

The Discord server-support flow performs a read-only detail lookup for the selected server using that customer's already-linked Client API key and requests the `egg` relationship (`GET /api/client/servers/{identifier}?include=egg`). The Pterodactyl 1.x Client `EggTransformer` exposes the Egg UUID and name; it does not expose the numeric Egg ID or author/maintainer. Orinoco therefore validates and uses the UUID as the exact identifier, with the verified name available for explicitly configured name-only scopes. An administrator-configured author/maintainer constraint cannot be verified from this Client API response and will not match unless a future trusted metadata source supplies it. The lookup is scoped to the selected server and does not require the master Application API key. If the Panel omits the relationship, denies access, or returns malformed metadata, Orinoco treats the Egg as unknown and uses global sources only. It must not derive an Egg identity from chat text, a model guess, Docker image alone, or an unverified display name. This is metadata discovery only: it does not inspect install scripts or grant file, console, or update access.


## MediaWiki and Fandom game wikis

Research now detects a MediaWiki Action API on the configured wiki origin and, when available, uses its read-only `api.php` endpoint to search article titles and retrieve plain-text extracts with article URLs and revision timestamps. API JSON is fetched through the same DNS-pinned public fetcher, with same-origin enforcement, response-size limits and request timeouts. If no supported Action API is found, the existing bounded same-origin sitemap/page crawler remains the fallback.

Fandom hosts many independent game communities. Register the individual community URL (for example, a game's `https://<community>.fandom.com/` address), not the Fandom network homepage `https://www.fandom.com/`. Give each community a clear label and game/product scope so its articles are not mixed with another game's documentation. Fandom's standard MediaWiki Action API is exposed at `/api.php`; Orinoco uses that core read-only API rather than undocumented Fandom-specific endpoints. Community wiki content is supporting reference material, not automatically authoritative: prioritise official game/vendor documentation where available, retain article links and revision dates, and make conflicting or stale information visible.

The MediaWiki provider is bounded to the configured page budget (1–250 articles per run), follows API continuation tokens with loop protection, and fetches article extracts in bounded batches. It stores revision timestamps and avoids rewriting unchanged article content when the fetched text and revision timestamp match. It still fetches the articles during each Research now run; conditional HTTP requests and a fully incremental refresh scheduler remain follow-up improvements. A successful run must not be described as a complete mirror of the wiki.


### robots.txt policy

The bounded website crawler reads the origin's `/robots.txt` before following discovered links or sitemap entries. It applies the most-specific matching Orinoco or wildcard user-agent group, supports `Allow`, `Disallow`, `*` wildcards and `$` end anchors, and resolves rules by longest match with `Allow` winning ties. Disallowed URLs are not fetched. If `robots.txt` cannot be fetched or decoded, the crawler indexes only the explicitly configured homepage and does not follow discovered links or sitemaps. The homepage is fetched because the administrator explicitly registered that source URL.
