# Research and Knowledge Subsystem

**Status: automatic shared research, public evidence caching, guarded public-answer caching and administrator-controlled static/volatile support knowledge freshness implemented in this branch; scheduled external source refresh remains planned.**

## Current behaviour

Research is part of the transport-neutral chat context builder. Web chat and Discord both call the same chat-turn service, so freshness detection and cached public evidence are shared.

When the administrator enables **Modules → Web research**, Orinoco can automatically search for questions involving:
- current/latest versions and releases;
- changelogs, release notes and patch notes;
- known bugs, compatibility and fixes;
- security updates, advisories and vulnerabilities;
- explicit research and troubleshooting requests.

Greetings and ordinary evergreen questions remain local-only. The administrator can disable automatic freshness detection separately while retaining explicit research requests (for example, “look this up”) and manually selected web search.

The separate shared support knowledge base has an explicit administrator-selected Static or Volatile freshness class. Volatile facts require a bounded review interval and a human source verification before retrieval; expiry or content/source edits suppress the entry until it is reviewed again. See [Support Knowledge Freshness](SUPPORT_KNOWLEDGE_FRESHNESS.md).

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

## Official Minecraft release adapters

Minecraft Java release questions use Mojang's official version manifest. The result keeps the stable release separate from the latest snapshot and independently checks server-software build metadata for the same game version:

- Paper stable builds are read from the official PaperMC v3 API.
- Purpur's latest build is read from its official version-specific downloads API. Orinoco checks the API response's project and Minecraft version before accepting the build number.
- Fabric Loader versions are read from Fabric Meta's version-specific compatibility endpoint. Orinoco queries the endpoint scoped to the exact Mojang-verified game version and accepts only structurally valid stable-loader metadata.
- Forge latest and recommended builds are read from Forge's official promotions document, using the exact `{Minecraft version}-latest` and `{Minecraft version}-recommended` keys. The two channels remain separate and may legitimately differ or be absent.
- NeoForge versions are read from the official Maven metadata for `net.neoforged:neoforge`. Orinoco maps the exact Minecraft release to NeoForge's documented legacy or 26.x version prefix, selects the highest numeric stable version, and reports prereleases separately.
- A PaperMC, Purpur, Fabric Meta, Forge or NeoForge outage does not invalidate a successfully verified Mojang release; the affected software is clearly marked unavailable instead of guessed.
- Minecraft Bedrock uses its separate official changelog and download-link sources. Bedrock client releases and dedicated-server packages remain distinct.

These provider records use a six-hour cache, retain their source URLs and fetch/expiry timestamps, and fall back to last-known-good data only with an explicit stale warning. This is release information only: it does not inspect a customer's installed server, choose an update strategy, download software or perform an update. The adapters currently cover Minecraft Java, Paper, Purpur, Fabric Loader, Forge, NeoForge and Bedrock; other games still require their own verified providers.

Provider references: [Mojang version manifest](https://piston-meta.mojang.com/mc/game/version_manifest_v2.json), [PaperMC API](https://fill.papermc.io/docs/), [Purpur downloads API](https://purpurmc.org/docs/purpur/), [Fabric Meta API](https://github.com/FabricMC/fabric-meta), [Forge promotions](https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json), [NeoForge Maven metadata](https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml), and [Mojang Bedrock release changelogs](https://feedback.minecraft.net/hc/en-us/sections/360001186971-Release-Changelogs).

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

Settings are persisted in Orinoco and applied after restarting the application from Pterodactyl. The SearXNG URL remains an administrator-managed setting.


### SearXNG public-instance pool

The administrator-managed **SearXNG service URL** setting accepts either the existing single URL or an ordered comma-separated/newline-separated list of up to 10 URLs:

```text
https://primary.example
https://backup-one.example,https://backup-two.example
```

The first address is the primary. Orinoco tries the remaining addresses only when an instance returns an HTTP error, times out, or provides an invalid response. A successful response with zero results is treated as a valid search and does not trigger unnecessary retries.

An instance that fails is temporarily skipped for 60 seconds. If every configured instance is cooling down, Orinoco probes the primary again so search cannot remain disabled indefinitely. This circuit-breaker state is process-local and resets when Orinoco restarts. Existing single-URL configurations continue to work unchanged.

Public instances are community-operated and may impose limits, change URLs or disappear. Use only instances whose operators' terms and privacy practices you accept; do not send credentials, customer details or private server data to public search services. A self-hosted instance remains the recommended production option.

## Next implementation stages

1. Add source-aware verification, release dates and stable/beta distinction, prioritising official release notes and security advisories.
2. Add a bounded, low-priority scheduled refresh queue for administrator-selected games and software. It must yield to active chat, inference, monitoring and support work, and pause under resource pressure.
3. Add Admin controls for watchlists, refresh intervals, cache statistics, source health and notifications.
4. Expand Discord/web parity tests and staging checks for fresh, stale, unavailable and inconclusive research.

Do not claim scheduled monitoring or verified version records until those stages are implemented and tested.
