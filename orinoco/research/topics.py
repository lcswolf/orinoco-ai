"""Curated public software topics for low-priority research refresh."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ResearchTopic:
    key: str
    setting_key: str
    query: str


RESEARCH_TOPICS: tuple[ResearchTopic, ...] = (
    ResearchTopic(
        "minecraft_bedrock",
        "research.refresh_minecraft_bedrock",
        "site:minecraft.net/en-us/article Minecraft Bedrock Edition latest stable release changelog",
    ),
    ResearchTopic(
        "minecraft_java",
        "research.refresh_minecraft_java",
        "site:minecraft.net/en-us/article Minecraft Java Edition latest stable release changelog",
    ),
    ResearchTopic(
        "pterodactyl_panel",
        "research.refresh_pterodactyl_panel",
        "site:github.com/pterodactyl/panel/releases Pterodactyl Panel latest stable release",
    ),
    ResearchTopic(
        "pterodactyl_wings",
        "research.refresh_pterodactyl_wings",
        "site:github.com/pterodactyl/wings/releases Pterodactyl Wings latest stable release",
    ),
    ResearchTopic(
        "security_advisories",
        "research.refresh_security_advisories",
        "Minecraft Pterodactyl server security advisories CVE official security advisory",
    ),
    ResearchTopic(
        "minecraft_plugins",
        "research.refresh_popular_plugins",
        "PaperMC Spigot Minecraft server plugins latest stable releases official",
    ),
    ResearchTopic(
        "minecraft_mods",
        "research.refresh_popular_mods",
        "Fabric Forge Minecraft mod loaders latest stable releases official",
    ),
)


def research_topic_for_message(message: str) -> str | None:
    """Map current public version/release/security questions to a curated topic."""
    normalized = " ".join(message.casefold().split())
    freshness_terms = (
        "latest", "current", "newest", "up to date", "up-to-date",
        "what version", "version", "release", "changelog", "release notes",
        "patch notes", "security", "cve", "vulnerability", "advisory",
    )
    if not any(term in normalized for term in freshness_terms):
        return None

    if any(term in normalized for term in ("security", "cve", "vulnerability", "advisory", "exploit")):
        return "security_advisories"
    if "minecraft" in normalized and "bedrock" in normalized:
        return "minecraft_bedrock"
    if "minecraft" in normalized and "java" in normalized:
        return "minecraft_java"
    if "pterodactyl" in normalized and "wings" in normalized:
        return "pterodactyl_wings"
    if "pterodactyl" in normalized:
        return "pterodactyl_panel"
    if "minecraft" in normalized and any(term in normalized for term in ("plugin", "plugins")):
        return "minecraft_plugins"
    if "minecraft" in normalized and any(term in normalized for term in ("mod", "mods", "fabric", "forge")):
        return "minecraft_mods"
    return None
