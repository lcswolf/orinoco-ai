# Pterodactyl Egg Catalogue Monitor

## Goal

Keep Orinoco's local view of the community Egg catalogue current so administrators can discover new Eggs and review upstream changes without manually checking the catalogue. This is a discovery and preparation feature, not an automatic Panel updater.

## Upstream source

Use the official catalogue JSON feed:

- Catalogue: https://eggs.pterodactyl.io/
- JSON feed: https://eggs.pterodactyl.io/api/eggs.json

The feed is a JSON array. Each entry currently exposes `id`, `name`, `description`, `category`, `repo`, `filePath`, `downloadUrl`, `lastUpdated`, `hash`, and `dockerImages`. The upstream `hash` is useful metadata, but Orinoco must calculate its own SHA-256 over every downloaded Egg JSON file and must not treat a catalogue hash alone as proof that a downloaded file is safe.

The catalogue is a discovery index. The actual Egg JSON is obtained from each entry's `downloadUrl`.

## Initial release scope

1. Fetch the catalogue on demand and on a configurable schedule (weekly by default).
2. Validate the feed shape, entry count, required fields, URLs and response size before accepting it.
3. Download and validate individual Egg JSON definitions through a bounded HTTPS fetcher. Restrict downloads to the official catalogue's approved upstream hosts/repositories; reject redirects to other origins.
4. Cache the last known-good catalogue and Egg JSON definitions with source URL, upstream hash, locally calculated SHA-256, fetched time and last successful check time.
5. Compare each check with the last known-good cache and classify entries as new, changed, unchanged or no longer listed.
6. Retain the last known-good cache if upstream is unavailable or malformed. Record a safe error classification and retry at the next scheduled check.
7. Expose a read-only administrator review screen/API showing new and changed Eggs and a structured diff of install script, startup command, Docker images, variables, configuration files and allocation/port metadata.
8. Let an administrator export a reviewed Egg JSON file for manual import into Pterodactyl Panel 1.x.

## Panel integration boundary

For Pterodactyl 1.x, the supported administrator workflow is to download an Egg JSON file and import it in Admin → Nests → Import Egg, selecting the target Nest. Do not assume the 2.x catalogue browser or Admin API is available on 1.x.

The 1.x Application API can be used read-only to inspect installed Nests/Eggs when a correctly scoped Application API credential is configured. It must not be treated as an Egg import/update API. The initial monitor must not write to the Panel, modify its database, call undocumented endpoints, or automatically overwrite an installed Egg.

A later stage may compare catalogue entries with installed Eggs and display likely matches. Matching must be explicit and conservative: catalogue slug/name similarity is not sufficient proof of identity. Prefer stable upstream metadata where available and retain the Panel's own Egg UUID/ID separately.

## Safety rules

- Never execute an Egg install script, startup command, repository code or downloaded binary during catalogue research.
- Never automatically import, overwrite, update or delete a Panel Egg.
- Never remove an Egg from the local cache merely because it disappeared from one catalogue response. Mark it as no longer listed and retain its last known-good definition for review.
- Before export, validate the Egg JSON structure and show the exact upstream source and local checksum.
- Highlight security-sensitive diffs: install script, Docker images, startup command, environment variables and configuration files.
- Preserve custom Panel Eggs. A catalogue update must never be assumed to be safe for an Egg that has been modified locally.
- Keep catalogue caching separate from the game/documentation knowledge cache; each has its own refresh policy and provenance.
- The default weekly schedule must be configurable and must not create a busy polling loop. Manual refresh is available to administrators.
- If the catalogue check fails, Orinoco must continue using the last known-good cache and must not claim that the cache is current.

## Delivery stages

### Stage 1 — Catalogue cache and change detection
Implemented in `orinoco/egg_catalogue.py`: fixed-source HTTPS feed client, strict feed/entry validation, persistent SQLite last-known-good cache, local SHA-256 of the raw feed, weekly configurable scheduler (default seven days), and administrator-only status/refresh endpoints. The monitor is enabled by default and can be disabled or configured for 1–30 days in Hosting support settings. The first scheduled check waits briefly after startup. No Panel writes are performed.

The catalogue index is cached separately from definition snapshots. Individual definitions can now be downloaded on administrator request, validated as JSON, hashed locally and stored as bounded version history (up to 20 versions per catalogue entry). The review endpoint reports changed top-level fields and flags security-sensitive sections such as scripts, startup, Docker images and configuration. Administrators can export an exact validated snapshot as a JSON attachment for manual Panel 1.x import. The export response includes the source snapshot SHA-256 in a response header. No scripts are executed and no Panel writes are performed.

### Stage 2 — Egg definition review
Implemented: administrator-triggered bounded definition download, schema validation, local SHA-256, up to 20 retained snapshots per Egg, field-level top-level change summaries, sensitive-field flags and validated JSON export for manual Panel 1.x import. The download URL must match the repository and file path recorded in the catalogue. The administrator dashboard now includes catalogue freshness, search, manual refresh, per-Egg definition fetch, retained version review and JSON export. The screen explains the Panel 1.x manual import route and makes clear that no customer servers are changed.

### Stage 3 — Installed Egg comparison
Implemented: an administrator-triggered, read-only comparison uses the Pterodactyl 1.x Application API Nest and Egg list endpoints. Requests are bounded, paginated, HTTPS-only, do not follow redirects, and return only safe Egg metadata (no scripts, variables or configuration bodies). Matching is deliberately limited to normalised exact names and is labelled low-confidence; it is never presented as verified identity. Unmatched Panel Eggs are listed separately. Missing API credentials or Egg/Nest read permission produces a clear error. No Panel writes or customer server changes are performed.

### Stage 4 — Knowledge integration
Use the verified Egg definition as structured reference material for Orinoco's game/server support knowledge. Keep provenance, Egg applicability and refresh timestamps attached to every item.
