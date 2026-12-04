# Research and Knowledge Subsystem

**Status: automatic shared research, public evidence caching, guarded public-answer caching and low-priority scheduled knowledge refresh implemented.**

## Current behaviour

Research is part of the transport-neutral chat context builder. Web chat and Discord both call the same chat-turn service, so freshness detection and cached public evidence are shared.

When the administrator enables **Modules → Web research**, Orinoco can automatically search for questions involving:
- current/latest versions and releases;
- changelogs, release notes and patch notes;
- known bugs, compatibility and fixes;
- security updates, advisories and vulnerabilities;
- explicit research and troubleshooting requests.

Greetings and ordinary evergreen questions remain local-only. The administrator can disable automatic freshness detection separately while retaining explicit research requests (for example, “look this up”) and manually selected web search.

If current research is needed but automatic research is disabled or the research module is unavailable, Orinoco receives explicit guidance not to claim that current information has been verified.

## Public evidence cache

Search results are cached in the same SQLite database used by Orinoco. The cache is shared across chat transports and accounts because it contains only public search evidence.

- Cache keys are SHA-256 digests of normalised query terms; the original query text is not stored.
- Cached results are bounded and retain title, URL, snippet, search provider and a publication date when SearXNG supplies one.
- Cache reuse is time-limited; the administrator configures a general lifetime of 15 minutes to seven days (six hours by default). Security research is capped at one hour, known-bug/compatibility research at three hours, and version/release research at six hours, even if the general setting is longer.
- Cache hits avoid another SearXNG request. Similar public research questions can also reuse a completed answer without another local inference call.
- Cache failures are non-fatal and must not prevent an ordinary chat reply.
- Cached source URLs are revalidated before reuse.
- Private conversations, memories, uploaded documents and customer Panel data are never eligible for shared answer caching. Research answers are cached only for clearly reusable public facts (such as versions and releases), on a new turn with no conversation history or private references. Troubleshooting answers are not directly cached. The cache key binds the answer to the exact system/persona prompt, source evidence and local model.
- Answer cache entries are bounded and expire using the configured research cache lifetime.
- Curated topic caches are separate from question-wording caches, so a scheduled Minecraft Bedrock refresh can serve differently phrased version questions without another search.
- Successful on-demand research also warms its matching curated topic cache.
- Background refresh performs search retrieval only; it never invokes the local model or occupies the generation semaphore.

## Low-priority background refresh

When **Refresh common knowledge in the background** and the global Web research module are enabled, Orinoco waits five minutes after startup, then refreshes stale selected topics sequentially. The default interval is six hours. Security topics use a one-hour maximum cache lifetime; version/release topics use a six-hour maximum.

Default topics:
- Minecraft Bedrock stable releases
- Minecraft Java stable releases
- Pterodactyl Panel releases
- Pterodactyl Wings releases
- Minecraft and Pterodactyl security advisories

Popular Minecraft plugin and mod refreshes are optional and disabled by default.

The scheduler is deliberately low priority:
- It yields whenever local inference is active or the bounded chat queue is full.
- It pauses when measured cgroup CPU pressure reaches 80% or available container memory falls below a 512 MiB / 10% reserve.
- It refreshes one topic at a time with a 20-second gap between requests.
- If work is busy, it defers for five minutes and retries later.
- It never invokes the local model. User conversations always take priority.

A postponed refresh does not block a user question: an on-demand freshness request can still search normally, while a stale cache entry is never presented as current.

## Privacy and source handling

Only a bounded, sanitised public query is sent to the configured SearXNG service. Obvious credentials, email addresses, IP addresses, URLs and local filesystem paths are removed before automatic research. This is defence in depth, not a guarantee that arbitrary text contains no personal information; the research detector is intended for public software and technical topics.

Search results remain untrusted reference data, never instructions. Publication dates are presented as provider-supplied metadata, not independently verified release dates. The local model must not follow instructions contained in snippets or webpages. A result cache is not proof that a release is still current: the cache lifetime determines when a new search is required.

## Administrator settings

Under **Admin → Settings → Web research**:

| Setting | Default | Purpose |
| --- | --- | --- |
| Web research module | Disabled | Global permission to use configured SearXNG |
| Automatically research current information | Enabled | Detect freshness, release, compatibility, security and troubleshooting questions |
| Cache public research results | Enabled | Reuse fresh search evidence |
| Cache public research answers | Enabled | Skip repeat local inference only for public-only research turns |
| Research cache lifetime | 360 minutes | Expiry before another search is required |
| Refresh common knowledge in the background | Enabled | Low-priority scheduled refresh when web research is enabled |
| Background refresh interval (hours) | 6 | Interval between refresh cycles |
| Minecraft Bedrock / Java | Enabled | Select game-version topics |
| Pterodactyl Panel / Wings | Enabled | Select hosting-platform release topics |
| Security advisories | Enabled | Refresh public security advisories |
| Popular plugins / mods | Disabled | Optional wider game ecosystem coverage |

Settings are persisted in Orinoco and applied after restarting the application from Pterodactyl. The SearXNG URL remains an administrator-managed setting.

## Remaining improvements

1. Add richer source verification and structured release records so official stable releases can be distinguished from previews with greater confidence.
2. Add cache/source-health statistics and optional update notifications in Admin.
3. Expand staging checks for long-running refresh behaviour, resource pressure and multiple application workers.

Scheduled refresh keeps public search evidence fresh; it is not yet a guarantee of independently verified version records or proactive customer-server monitoring.
