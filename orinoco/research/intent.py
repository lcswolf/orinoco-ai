"""Conservative intent detection for automatic, freshness-aware research."""
from __future__ import annotations

import re


_FRESHNESS_PHRASES = (
    "up to date",
    "up-to-date",
    "latest version",
    "current version",
    "newest version",
    "latest release",
    "current release",
    "newest release",
    "is this the latest",
    "is this current",
    "has this been updated",
    "when was this released",
    "release notes",
    "changelog",
    "patch notes",
    "security advisory",
    "security advisories",
    "security update",
    "security updates",
    "vulnerability",
    "vulnerabilities",
    "known bugs",
    "known issues",
    "known vulnerability",
    "known bug",
    "known issue",
    "has this been fixed",
    "compatibility issue",
    "version compatible",
    "check for updates",
    "check the updates",
)

_EXPLICIT_RESEARCH_PHRASES = (
    "research this",
    "look this up",
    "look it up",
    "search the web",
    "search online",
    "check online",
    "check the internet",
    "check this error",
    "investigate this error",
    "find the cause",
    "find a fix",
    "find the latest",
    "check the latest",
    "troubleshoot",
    "what does this error mean",
    "why am i getting",
    "why is this error",
)

def has_version_token(value: str) -> bool:
    """Recognise dotted numeric versions without a backtracking regex."""
    for raw_token in value.casefold().replace("=", " ").replace(":", " ").split():
        candidate = raw_token.strip(".,!?;()[]{}<>\\\"'")
        candidate = candidate.lstrip("v")
        candidate = candidate.split("-", 1)[0].split("+", 1)[0]
        parts = candidate.split(".")
        if 1 < len(parts) <= 5 and all(part.isdigit() for part in parts):
            return True
    return False


def is_explicit_research_request(message: str) -> bool:
    """Identify a direct user request to research, search or investigate."""
    normalized = " ".join(message.casefold().split())[:4000]
    return bool(normalized) and any(
        phrase in normalized for phrase in _EXPLICIT_RESEARCH_PHRASES
    )


def should_research(message: str, *, explicitly_requested: bool = False) -> bool:
    """Return whether a turn needs current public evidence.

    The detector is deliberately conservative: ordinary evergreen questions and
    greetings remain local-only, while explicit research, freshness, release,
    compatibility, security and troubleshooting requests are eligible.
    """
    if explicitly_requested or is_explicit_research_request(message):
        return True
    normalized = " ".join(message.casefold().split())[:4000]
    if not normalized:
        return False
    if any(phrase in normalized for phrase in _FRESHNESS_PHRASES):
        return True
    # Unknown game-administration questions should be researched rather than
    # guessed. Known, curated FAQs are answered locally before this detector.
    game_subject = any(term in normalized for term in (
        "minecraft", "bedrock", "java edition", "rust", "terraria", "ark",
    ))
    command_intent = any(term in normalized for term in (
        "command", "gamerule", "console command", "server setting",
        "configuration option", "config option",
    ))
    action_intent = any(term in normalized for term in (
        "turn off", "disable", "enable", "change", "set ", "stop ",
        "allow ", "prevent ", "configure",
    ))
    if game_subject and command_intent and action_intent:
        return True
    freshness_terms = ("latest", "current", "newest", "up to date", "up-to-date")
    software_subjects = (
        "version", "release", "build", "patch", "minecraft", "bedrock",
        "pterodactyl", "wings", "plugin", "mod", "software", "security",
        "linux", "ubuntu", "package", "game",
    )
    has_software_subject = any(subject in normalized for subject in software_subjects)
    if any(term in normalized for term in freshness_terms) and has_software_subject:
        return True
    if "what version" in normalized and has_software_subject:
        return True
    has_version = has_version_token(normalized)
    has_version_context = any(
        token in normalized
        for token in ("version", "release", "build", "patch", "minecraft", "plugin", "mod")
    )
    return has_version and has_version_context and any(
        token in normalized
        for token in ("latest", "current", "new", "update", "compatible", "supported")
    )



def build_public_research_query(message: str) -> str:
    """Reduce a chat message to a bounded public query before it leaves the VPS.

    Obvious credentials, contact details, network addresses, URLs and local paths
    are removed. This is defence in depth, not a guarantee that arbitrary prose
    contains no personal information; callers should use this only for questions
    whose subject is public software or public technical information.
    """
    value = message[:4000]
    value = re.sub(r"(?i)\bbearer\s+[^\s,;]+", " ", value)
    secret_names = r"(?i)\b(?:token|password|passwd|secret|api[_ -]?key|authorization|cookie|session)"
    value = re.sub(secret_names + r"\s*[:=]\s*[^\s,;]+", " ", value)
    value = re.sub(secret_names + r"\s+[^\s,;]+", " ", value)
    value = re.sub(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", " ", value)
    value = re.sub(r"(?i)\b(?:i|my|mine|we|us|our|ours)\b", " ", value)
    value = re.sub(r"(?i)\b[a-z0-9-]+\.(?:com|net|org|co\.uk|uk|io|dev|app|gg|info)\b", " ", value)
    value = re.sub(r"https?://\S+", " ", value)
    def redact_ip_or_keep_version(match: re.Match[str]) -> str:
        prefix = value[max(0, match.start() - 32):match.start()].casefold()
        prefix_words = prefix.rstrip().rstrip(":=").split()
        final_prefix_word = prefix_words[-1] if prefix_words else ""
        is_version_context = final_prefix_word in {"version", "build", "release", "patch"}
        return match.group(0) if is_version_context else " "

    value = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", redact_ip_or_keep_version, value)
    value = re.sub(r"\b[0-9a-f]{8}-[0-9a-f-]{27,}\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"(?<![A-Za-z0-9])[A-Za-z]:\\[^\s]+", " ", value)
    value = re.sub(r"(?<![A-Za-z0-9])/[^\s]+", " ", value)
    value = re.sub(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b", " ", value)
    value = re.sub(r"\b[A-Za-z0-9_+/=-]{32,}\b", " ", value)
    value = " ".join(value.split())
    return value[:300].strip()



def is_cacheable_public_question(message: str) -> bool:
    """Allow direct answer reuse only for clearly public, reusable facts."""
    normalized = " ".join(message.casefold().split())[:4000]
    if re.search(r"\b(?:i|my|mine|we|us|our|ours)\b", normalized):
        return False
    public_markers = (
        "what version",
        "latest version",
        "current version",
        "newest version",
        "latest release",
        "current release",
        "newest release",
        "up to date",
        "up-to-date",
        "release notes",
        "changelog",
        "patch notes",
        "security advisory",
        "security advisories",
        "security update",
        "security updates",
        "known vulnerability",
        "known vulnerabilities",
        "known bug",
        "known bugs",
        "known issue",
        "known issues",
        "compatibility issue",
    )
    if any(marker in normalized for marker in public_markers):
        return True
    freshness_terms = ("latest", "current", "newest", "up to date", "up-to-date")
    software_subjects = (
        "version", "release", "build", "patch", "minecraft", "bedrock",
        "pterodactyl", "wings", "plugin", "mod", "software", "security",
        "linux", "ubuntu", "package", "game",
    )
    if any(term in normalized for term in freshness_terms) and any(
        subject in normalized for subject in software_subjects
    ):
        return True
    return (
        has_version_token(normalized)
        and any(word in normalized for word in ("latest", "current", "newest", "supported"))
        and any(word in normalized for word in ("version", "release", "build", "minecraft", "plugin", "mod"))
    )



def research_cache_ttl_seconds(message: str, configured_minutes: int) -> int:
    """Apply shorter freshness windows to high-risk public information."""
    minutes = max(15, min(int(configured_minutes), 10080))
    normalized = message.casefold()
    if any(term in normalized for term in ("security", "vulnerability", "cve", "exploit", "advisory")):
        minutes = min(minutes, 60)
    elif any(term in normalized for term in ("latest", "current", "newest", "up to date", "version", "release")):
        minutes = min(minutes, 360)
    elif any(term in normalized for term in ("known bug", "known issue", "compatibility", "error", "troubleshoot")):
        minutes = min(minutes, 180)
    return minutes * 60
