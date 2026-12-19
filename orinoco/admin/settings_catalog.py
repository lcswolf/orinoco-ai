"""Typed, non-secret application settings catalogue.

Persisted values override legacy environment fallbacks after process restart.
Credentials and deployment-only values are deliberately excluded.
"""
from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import PurePosixPath

from orinoco.db import get_application_settings, get_database_path

SettingType = Literal["boolean", "integer", "string"]


@dataclass(frozen=True)
class SettingDefinition:
    key: str
    title: str
    description: str
    group: str
    kind: SettingType
    environment_name: str
    default: object
    minimum: int | None = None
    maximum: int | None = None
    choices: tuple[str, ...] = ()
    allow_empty: bool = False
    allow_custom_choices: bool = False
    max_length: int = 120
    example: str = ""


SETTINGS: tuple[SettingDefinition, ...] = (
    SettingDefinition("ai.model", "AI model", "Local Ollama model used for replies.", "AI & performance", "string", "AI_MODEL", "qwen3:4b-instruct", choices=("qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b", "qwen3:4b", "qwen3:4b-instruct"), allow_custom_choices=True),
    SettingDefinition("ai.auto_download_model", "Download selected model automatically", "Download the selected supported model on restart when it is not already installed.", "AI & performance", "boolean", "AUTO_DOWNLOAD_MODEL", True),
    SettingDefinition("ai.context", "Context length", "Maximum model context tokens. 4096 is recommended for typical 4–8 GB VPS plans; 2048 reduces memory use and 8192 suits larger systems.", "AI & performance", "integer", "MODEL_CONTEXT", 4096, 2048, 8192, choices=("2048", "4096", "8192"), allow_custom_choices=True),
    SettingDefinition("ai.threads", "Inference threads", "Zero selects automatic resource-aware detection.", "AI & performance", "integer", "AI_THREADS", 0, 0, 64),
    SettingDefinition("ai.cpu_mode", "CPU performance mode", "Choose automatic adaptation, conservative CPU use or maximum performance.", "AI & performance", "string", "ORINOCO_CPU_MODE", "auto", choices=("auto", "conservative", "performance")),
    SettingDefinition("ai.keep_alive", "Model keep-alive", "How long Ollama keeps the model loaded.", "AI & performance", "string", "OLLAMA_KEEP_ALIVE", "15m0s"),
    SettingDefinition("ai.reasoning_max_effort", "Maximum reasoning effort", "Highest reasoning effort Orinoco may select automatically. Higher levels will be available only where the selected model supports them and resource limits allow.", "AI & performance", "string", "ORINOCO_AI_REASONING_MAX_EFFORT", "deep", choices=("quick", "standard", "deep", "expert")),
    SettingDefinition("research.searxng_url", "SearXNG service URL(s)", "Primary SearXNG URL followed by optional comma- or newline-separated fallback instance URLs (up to 10 total).", "Web research", "string", "SEARXNG_URL", "", allow_empty=True, max_length=2048, example="https://primary.example,https://backup.example"),
    SettingDefinition("research.auto_search", "Automatically research current information", "Automatically use public web research for freshness, release, compatibility, security and troubleshooting questions when web research is enabled.", "Web research", "boolean", "ORINOCO_RESEARCH_AUTO_SEARCH", True),
    SettingDefinition("research.cache_enabled", "Cache public research results", "Reuse fresh public search evidence across Discord and web chat without storing original user queries.", "Web research", "boolean", "ORINOCO_RESEARCH_CACHE_ENABLED", True),
    SettingDefinition("research.answer_cache_enabled", "Cache public research answers", "Reuse completed answers only when the turn contains public research and no private conversation, memory, document or customer context.", "Web research", "boolean", "ORINOCO_RESEARCH_ANSWER_CACHE_ENABLED", True),
    SettingDefinition("research.cache_ttl_minutes", "Research cache lifetime (minutes)", "How long public search evidence may be reused before another search is required.", "Web research", "integer", "ORINOCO_RESEARCH_CACHE_TTL_MINUTES", 360, 15, 10080),
    SettingDefinition("modules.web_research", "Web research", "Allow local SearXNG-backed web research.", "Modules", "boolean", "ENABLE_WEB_SEARCH", False),
    SettingDefinition("modules.business_knowledge", "Business knowledge", "Use indexed public business website information in web chat and approved Discord contexts.", "Modules", "boolean", "ENABLE_BUSINESS_KNOWLEDGE", False),
    SettingDefinition("modules.sales_assistant", "Sales assistant", "Recommend active WHMCS products using a freshly checked catalogue. This never creates orders or tickets.", "Modules", "boolean", "ENABLE_SALES_ASSISTANT", False),
    SettingDefinition("modules.discord", "Discord text", "Enable the Discord text assistant.", "Modules", "boolean", "ENABLE_DISCORD", False),
    SettingDefinition("hosting.panel_url", "Game Panel URL", "Operator-owned HTTPS address for the Cymru Hosting Game Panel.", "Hosting support", "string", "ORINOCO_PTERODACTYL_URL", "", allow_empty=True, example="https://panel.example.com"),
    SettingDefinition("eggs.catalogue_monitor_enabled", "Monitor game server installation catalogue", "Check the official game server installation catalogue in read-only mode. This never imports or overwrites Game Panel definitions.", "Hosting support", "boolean", "ORINOCO_EGG_CATALOGUE_MONITOR_ENABLED", True),
    SettingDefinition("eggs.catalogue_interval_days", "Installation catalogue check interval (days)", "How often Orinoco checks the official installation catalogue. Manual refresh remains available to administrators.", "Hosting support", "integer", "ORINOCO_EGG_CATALOGUE_INTERVAL_DAYS", 7, 1, 30),
    SettingDefinition("hosting.customer_power_actions_enabled", "Customer server power actions", "Allow linked customers to request start, stop and restart operations through Discord DMs. Each request requires exact confirmation, current server ownership and provider permission. Disabled by default; restart Orinoco after changing.", "Hosting support", "boolean", "ORINOCO_HOSTING_POWER_ACTIONS_ENABLED", False),
    SettingDefinition("business.website_url", "Business website URL", "Public HTTPS website used as the source for business and service information.", "Business knowledge", "string", "ORINOCO_BUSINESS_WEBSITE_URL", "", allow_empty=True, max_length=2048, example="https://www.example.com"),
    SettingDefinition("business.website_max_pages", "Maximum website pages to index", "Upper limit for each manual website index run. Lower values reduce bandwidth and storage use.", "Business knowledge", "integer", "ORINOCO_BUSINESS_WEBSITE_MAX_PAGES", 20, 1, 20),
    SettingDefinition("business.whmcs_url", "WHMCS installation URL", "Public HTTPS base URL of the WHMCS client area. Live products and prices will be read from its API.", "Business knowledge", "string", "ORINOCO_WHMCS_URL", "", allow_empty=True, max_length=2048, example="https://billing.example.com/clientarea.php"),
    SettingDefinition("business.catalogue_cache_ttl_minutes", "WHMCS catalogue cache lifetime", "Maximum age of cached public products and prices. Expired prices are never reused as current.", "Business knowledge", "integer", "ORINOCO_BUSINESS_CATALOGUE_CACHE_TTL_MINUTES", 5, 1, 30),
    SettingDefinition("modules.hosting_support", "Hosting support", "Enable customer-authorised Game Panel support.", "Modules", "boolean", "ENABLE_HOSTING_SUPPORT", False),
    SettingDefinition("modules.hosting_monitoring", "Proactive hosting monitoring", "Allow explicitly opted-in customers to schedule read-only health checks for their own Pterodactyl servers. Off by default; requires restart.", "Modules", "boolean", "ENABLE_HOSTING_MONITORING", False),
    SettingDefinition("hosting.monitoring_interval_seconds", "Normal monitoring interval", "Default interval for customer-opted-in server checks. The scheduler may delay checks under load or provider rate limits.", "Hosting support", "string", "ORINOCO_HOSTING_MONITORING_INTERVAL", "900", choices=("600", "900", "1200", "1800")),
    SettingDefinition("hosting.monitoring_max_concurrency", "Monitoring worker concurrency", "Maximum simultaneous read-only monitoring checks across all customers.", "Hosting support", "integer", "ORINOCO_HOSTING_MONITORING_MAX_CONCURRENCY", 2, 1, 8),
    SettingDefinition("modules.game_server_status", "Game server status", "Enable approved Minecraft Java TCP and Bedrock UDP status checks.", "Modules", "boolean", "ENABLE_GAME_SERVER_STATUS", False),
    SettingDefinition("system.timezone", "Server timezone", "Timezone used for scheduled tasks and local-time display.", "General", "string", "TIMEZONE", "Europe/London", choices=("Europe/London", "Europe/Dublin", "Europe/Paris", "Europe/Berlin", "UTC", "America/New_York", "America/Los_Angeles", "Asia/Tokyo", "Australia/Sydney"), allow_custom_choices=True),
    SettingDefinition("backups.enabled", "Automatic encrypted backups", "Enable Orinoco daily encrypted backup scheduler.", "Backups", "boolean", "ORINOCO_BACKUP_ENABLED", False),
    SettingDefinition("backups.time", "Daily backup time", "Local time for daily backup in 24-hour HH:MM format.", "Backups", "string", "ORINOCO_BACKUP_TIME", "03:00"),
    SettingDefinition("backups.retention_days", "Local backup retention", "Number of days to keep completed local backups.", "Backups", "integer", "ORINOCO_BACKUP_RETENTION_DAYS", 14, 1, 365),
    SettingDefinition("backups.s3_endpoint", "S3-compatible endpoint", "Optional HTTPS endpoint for encrypted off-site backups.", "Backups", "string", "ORINOCO_BACKUP_S3_ENDPOINT", "", allow_empty=True, example="https://s3.eu-west-2.amazonaws.com"),
    SettingDefinition("backups.s3_bucket", "S3 bucket", "Private object-storage bucket for encrypted backups.", "Backups", "string", "ORINOCO_BACKUP_S3_BUCKET", "", allow_empty=True, example="orinoco-backups"),
    SettingDefinition("backups.s3_region", "S3 region", "Object-storage region name.", "Backups", "string", "ORINOCO_BACKUP_S3_REGION", "us-east-1", choices=("us-east-1", "us-west-2", "eu-west-1", "eu-west-2", "eu-central-1", "ap-southeast-1", "ap-northeast-1", "auto"), allow_custom_choices=True),
    SettingDefinition("backups.s3_prefix", "S3 object prefix", "Folder-like prefix used for encrypted backup objects.", "Backups", "string", "ORINOCO_BACKUP_S3_PREFIX", "orinoco"),
    SettingDefinition("privacy.auto_save_memories", "Automatic memory saving", "Save useful, non-sensitive memories from chats when each user allows it.", "Privacy & memory", "boolean", "AUTO_SAVE_MEMORIES", True),
    SettingDefinition("security.cookie_secure", "Secure session cookies", "Keep enabled for HTTPS deployments. Disable only on an isolated staging server accessed directly over plain HTTP; never disable on a public production service.", "Privacy & security", "boolean", "ORINOCO_COOKIE_SECURE", True),
    SettingDefinition("security.trusted_proxy_ips", "Trusted reverse-proxy IPs", "Comma-separated measured proxy peer IPs or narrow CIDR ranges. Never use wildcard or broad networks; configure only after verifying the actual proxy peer.", "Privacy & security", "string", "ORINOCO_TRUSTED_PROXY_IPS", "", allow_empty=True, max_length=512, example="192.0.2.10 or 192.0.2.0/24 (replace with your verified proxy IP)"),
    SettingDefinition("limits.memories_per_user", "Memories per user", "Maximum personal memories retained for each account.", "Capacity & storage", "integer", "ORINOCO_MAX_MEMORIES_PER_USER", 100, 1, 1000),
    SettingDefinition("limits.chat_requests_per_minute", "Chat requests per user per minute", "Maximum web chat submissions accepted from one account in a rolling minute.", "Capacity & storage", "integer", "ORINOCO_CHAT_REQUESTS_PER_MINUTE", 10, 1, 120),
    SettingDefinition("limits.max_pending_generations", "Maximum waiting chat requests", "Additional chat requests admitted while the single local model generation slot is occupied. Set to zero to allow only one active request.", "Capacity & storage", "integer", "ORINOCO_MAX_PENDING_GENERATIONS", 8, 0, 32),
    SettingDefinition("discord.status_posts_enabled", "Discord server status posts", "Allow linked customers to explicitly create one updating server-status message in a Discord channel. Disabled by default; requires Discord and Game Panel support.", "Discord", "boolean", "ORINOCO_DISCORD_STATUS_POSTS_ENABLED", False),
    SettingDefinition("discord.dm_support_enabled", "Discord direct-message support", "Allow customers to ask Orinoco general questions privately by DM. Customer-specific server information still requires a linked Orinoco account.", "Discord", "boolean", "ORINOCO_DISCORD_DM_SUPPORT_ENABLED", True),
    SettingDefinition("discord.queue_size", "Discord incoming queue size", "Maximum Discord messages held for processing at once. Keep this modest on smaller VPS plans.", "Discord", "integer", "ORINOCO_DISCORD_QUEUE_SIZE", 8, 1, 64),
    SettingDefinition("discord.user_rate_limit", "Discord messages per user per minute", "Maximum accepted messages from one linked Discord user in a rolling minute.", "Discord", "integer", "ORINOCO_DISCORD_USER_RATE_LIMIT", 10, 1, 120),
    SettingDefinition("discord.channel_rate_limit", "Discord messages per channel per minute", "Maximum accepted messages across one Discord channel in a rolling minute.", "Discord", "integer", "ORINOCO_DISCORD_CHANNEL_RATE_LIMIT", 30, 1, 300),
    SettingDefinition("discord.ack_delay_seconds", "Processing acknowledgement delay (seconds)", "Delay before Orinoco posts a processing notice. Quick replies remain uncluttered.", "Discord", "string", "ORINOCO_DISCORD_ACK_DELAY_SECONDS", "2.0", max_length=8),
    SettingDefinition("discord.ack_processing_message", "Processing acknowledgement", "Message posted when a Discord reply takes longer than the configured delay.", "Discord", "string", "ORINOCO_DISCORD_ACK_MESSAGE", "👋 Got it! I'm working on your question now. Just a moment!", max_length=1800),
    SettingDefinition("discord.ack_queued_message", "Queued acknowledgement", "Message posted when a Discord request is accepted behind other work.", "Discord", "string", "ORINOCO_DISCORD_QUEUED_MESSAGE", "👋 Got it! Your question is queued and Orinoco will work on it as soon as the current request finishes.", max_length=1800),
    SettingDefinition("discord.ack_error_message", "Processing error message", "Friendly notice posted if a queued Discord request cannot be completed.", "Discord", "string", "ORINOCO_DISCORD_ERROR_MESSAGE", "Sorry, I couldn't complete that request. Please try again in a little while.", max_length=1800),
    SettingDefinition("discord.reassurance_enabled", "Long-request reassurance", "Send one follow-up reassurance if a Discord request is still processing after its delay. Cancelled automatically when the request completes or fails.", "Discord", "boolean", "ORINOCO_DISCORD_REASSURANCE_ENABLED", True),
    SettingDefinition("discord.reassurance_delay_seconds", "Reassurance delay (seconds)", "Wait this long after the initial processing or queued notice before sending one reassurance. Allowed range: 5–600 seconds.", "Discord", "integer", "ORINOCO_DISCORD_REASSURANCE_DELAY_SECONDS", 30, 5, 600),
    SettingDefinition("discord.reassurance_message_en", "Reassurance message (English)", "Editable English follow-up sent at most once per request.", "Discord", "string", "ORINOCO_DISCORD_REASSURANCE_MESSAGE_EN", "Thanks for waiting — I haven't forgotten about your request. I'm still working on it.", max_length=1800),
    SettingDefinition("discord.reassurance_message_cy", "Reassurance message (Welsh)", "Editable Welsh follow-up sent at most once per request.", "Discord", "string", "ORINOCO_DISCORD_REASSURANCE_MESSAGE_CY", "Diolch am aros — dw i heb anghofio am eich cais. Dw i dal yn gweithio arno.", max_length=1800),
    SettingDefinition("limits.request_body_bytes", "Maximum request size (bytes)", "Application-level HTTP request body limit. Keep the reverse-proxy limit aligned.", "Capacity & storage", "integer", "ORINOCO_MAX_REQUEST_BODY_BYTES", 12582912, 1024, 67108864),
    SettingDefinition("documents.user_quota_bytes", "Personal document storage (bytes)", "Combined storage allowance for each user's private document library.", "Documents", "integer", "ORINOCO_USER_DOCUMENT_QUOTA_BYTES", 52428800, 1048576, 10737418240),
    SettingDefinition("documents.user_quota_files", "Personal document file count", "Maximum number of files in each user's private document library.", "Documents", "integer", "ORINOCO_USER_DOCUMENT_QUOTA_FILES", 20, 1, 1000),
    SettingDefinition("documents.shared_quota_bytes", "Shared document storage (bytes)", "Combined storage allowance for the administrator-managed shared library.", "Documents", "integer", "ORINOCO_SHARED_DOCUMENT_QUOTA_BYTES", 209715200, 1048576, 10737418240),
    SettingDefinition("documents.shared_quota_files", "Shared document file count", "Maximum number of files in the administrator-managed shared library.", "Documents", "integer", "ORINOCO_SHARED_DOCUMENT_QUOTA_FILES", 50, 1, 5000),
)

_BY_KEY = {setting.key: setting for setting in SETTINGS}


def _environment_value(setting: SettingDefinition) -> object:
    raw = os.environ.get(setting.environment_name)
    if raw is None:
        return setting.default
    if setting.kind == "boolean":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if setting.kind == "integer":
        try:
            return int(raw)
        except ValueError:
            return setting.default
    return raw.strip()



def _is_valid_keep_alive(value: str) -> bool:
    """Parse duration segments in linear time without a backtracking regex."""
    if value == "-1":
        return True
    units = ("ns", "us", "µs", "ms", "s", "m", "h")
    position = 0
    length = len(value)
    while position < length:
        digit_start = position
        while position < length and "0" <= value[position] <= "9":
            position += 1
        if position == digit_start:
            return False
        unit = next((candidate for candidate in units if value.startswith(candidate, position)), None)
        if unit is None:
            return False
        position += len(unit)
    return position > 0

def validate_setting_value(setting: SettingDefinition, value: object) -> object:
    """Validate one non-secret setting using its declared type and bounds."""
    if setting.kind == "boolean":
        if type(value) is not bool:
            raise ValueError(f"{setting.title} must be true or false.")
        return value
    if setting.kind == "integer":
        if type(value) is not int:
            raise ValueError(f"{setting.title} must be a whole number.")
        if setting.minimum is not None and value < setting.minimum:
            raise ValueError(f"{setting.title} must be at least {setting.minimum}.")
        if setting.maximum is not None and value > setting.maximum:
            raise ValueError(f"{setting.title} must be no more than {setting.maximum}.")
        if setting.choices and str(value) not in setting.choices and not setting.allow_custom_choices:
            raise ValueError(f"{setting.title} must be one of: {', '.join(setting.choices)}.")
        return value
    if not isinstance(value, str):
        raise ValueError(f"{setting.title} must be text.")
    value = value.strip()
    if not value and setting.allow_empty:
        return ""
    if not value or len(value) > setting.max_length:
        raise ValueError(f"{setting.title} must contain between 1 and {setting.max_length} characters.")
    if setting.key == "discord.ack_delay_seconds":
        try:
            delay_seconds = float(value)
        except ValueError as exc:
            raise ValueError("Discord acknowledgement delay must be a number from 0.5 to 10 seconds.") from exc
        if not 0.5 <= delay_seconds <= 10.0:
            raise ValueError("Discord acknowledgement delay must be from 0.5 to 10 seconds.")
    if setting.key == "security.trusted_proxy_ips" and value:
        entries = [item.strip() for item in value.split(",")]
        if len(entries) > 32 or any(not item for item in entries):
            raise ValueError("Trusted proxy allowlist must contain 1–32 comma-separated IP addresses or narrow CIDR ranges.")
        for item in entries:
            try:
                network = ipaddress.ip_network(item, strict=False)
            except ValueError as exc:
                raise ValueError("Trusted proxy entries must be valid IP addresses or CIDR ranges.") from exc
            minimum_prefix = 24 if network.version == 4 else 64
            if network.prefixlen < minimum_prefix or network.network_address.is_unspecified or network.network_address.is_multicast:
                raise ValueError("Trusted proxy networks must be narrow (IPv4 /24 or narrower, IPv6 /64 or narrower) and cannot be wildcard, unspecified or multicast ranges.")
    if setting.key == "research.searxng_url" and value:
        endpoints = [item.strip().rstrip("/") for item in re.split(r"[,\n\r]+", value)]
        if not endpoints or len(endpoints) > 10 or any(not item for item in endpoints):
            raise ValueError("Configure between 1 and 10 SearXNG URLs, separated by commas or new lines.")
        if len(set(endpoints)) != len(endpoints):
            raise ValueError("SearXNG URLs must be unique.")
        for endpoint in endpoints:
            try:
                parsed = urlsplit(endpoint)
                _ = parsed.port
            except ValueError as exc:
                raise ValueError("Each SearXNG URL must be a valid HTTP or HTTPS service address.") from exc
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("Each SearXNG URL must be a valid HTTP or HTTPS service address without credentials, query parameters or fragments.")
    if setting.key in {"business.website_url", "business.whmcs_url"} and value:
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Business website and WHMCS URLs must be valid HTTPS addresses.") from exc
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Business website and WHMCS URLs must be valid HTTPS addresses without embedded credentials or query parameters.")
        if port not in {None, 443}:
            raise ValueError("Business website and WHMCS URLs must use the standard HTTPS port.")
        value = value.rstrip("/")
    if setting.key == "hosting.panel_url" and value:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Game Panel URL must be a valid HTTPS address without credentials or query parameters.")
    if setting.key == "backups.s3_endpoint" and value:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("S3 endpoint must be a valid HTTPS address without embedded credentials or query parameters.")
    if setting.key == "backups.s3_bucket" and value and not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", value):
        raise ValueError("S3 bucket name must use 3–63 lowercase letters, numbers, dots or hyphens.");
    if setting.key == "backups.time" and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("Daily backup time must use 24-hour HH:MM format.")
    if setting.key == "system.timezone":
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Choose a valid IANA timezone, such as Europe/London.") from exc
    if setting.key == "backups.s3_prefix" and any(part in {".", ".."} for part in PurePosixPath(value).parts):
        raise ValueError("S3 object prefix contains an unsafe path component.")
    if setting.key == "ai.model" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}", value):
        raise ValueError("AI model name contains unsupported characters.")
    if setting.key == "ai.keep_alive" and not _is_valid_keep_alive(value):
        raise ValueError("Model keep-alive must be a duration such as 15m or -1.")
    if setting.choices and value not in setting.choices and not setting.allow_custom_choices:
        raise ValueError(f"{setting.title} is not an available option.")
    return value


def describe_settings() -> dict[str, object]:
    """Return active and pending safe metadata without exposing credentials."""
    from orinoco.runtime_settings import get_runtime_setting

    stored = get_application_settings(database_path=get_database_path())
    result = []
    for setting in SETTINGS:
        active = get_runtime_setting(setting.key)
        pending = stored.get(setting.key)
        has_pending = setting.key in stored and pending != active
        result.append({
            "key": setting.key,
            "title": setting.title,
            "description": setting.description,
            "group": setting.group,
            "type": setting.kind,
            "minimum": setting.minimum,
            "maximum": setting.maximum,
            "max_length": setting.max_length,
            "example": setting.example,
            "choices": list(setting.choices),
            "current_value": active,
            "pending_value": pending,
            "has_pending_change": has_pending,
            "activation": "restart_required" if has_pending else "active",
        })
    return {
        "settings": result,
        "effective_source": "saved_settings_with_environment_fallback",
        "runtime_migration_complete": True,
        "restart_required": any(item["has_pending_change"] for item in result),
    }

def validate_settings_payload(values: object) -> dict[str, object]:
    """Validate a batch against the allowlisted catalogue."""
    if not isinstance(values, dict) or not values:
        raise ValueError("Choose at least one setting to save.")
    validated: dict[str, object] = {}
    for key, value in values.items():
        setting = _BY_KEY.get(key) if isinstance(key, str) else None
        if setting is None:
            raise ValueError("One or more settings are not available for editing.")
        validated[key] = validate_setting_value(setting, value)
    return validated