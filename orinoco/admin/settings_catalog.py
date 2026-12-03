"""Typed, non-secret application settings catalogue.

Persisted values override legacy environment fallbacks after process restart.
Credentials and deployment-only values are deliberately excluded.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import PurePosixPath
import ipaddress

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


SETTINGS: tuple[SettingDefinition, ...] = (
    SettingDefinition("ai.model", "AI model", "Local Ollama model used for replies.", "AI & performance", "string", "AI_MODEL", "qwen3:4b", choices=("qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b", "qwen3:4b"), allow_custom_choices=True),
    SettingDefinition("ai.auto_download_model", "Download selected model automatically", "Download the selected supported model on restart when it is not already installed.", "AI & performance", "boolean", "AUTO_DOWNLOAD_MODEL", True),
    SettingDefinition("ai.context", "Context length", "Maximum model context tokens.", "AI & performance", "integer", "MODEL_CONTEXT", 2048, 1024, 8192),
    SettingDefinition("ai.threads", "Inference threads", "Zero selects automatic resource-aware detection.", "AI & performance", "integer", "AI_THREADS", 0, 0, 64),
    SettingDefinition("ai.cpu_mode", "CPU performance mode", "Choose automatic adaptation, conservative CPU use or maximum performance.", "AI & performance", "string", "ORINOCO_CPU_MODE", "auto", choices=("auto", "conservative", "performance")),
    SettingDefinition("ai.keep_alive", "Model keep-alive", "How long Ollama keeps the model loaded.", "AI & performance", "string", "OLLAMA_KEEP_ALIVE", "15m0s"),
    SettingDefinition("research.searxng_url", "SearXNG service URL", "Address of the local SearXNG service used for web research.", "Web research", "string", "SEARXNG_URL", "", allow_empty=True),
    SettingDefinition("modules.web_research", "Web research", "Allow local SearXNG-backed web research.", "Modules", "boolean", "ENABLE_WEB_SEARCH", False),
    SettingDefinition("modules.discord", "Discord text", "Enable the Discord text assistant.", "Modules", "boolean", "ENABLE_DISCORD", False),
    SettingDefinition("hosting.panel_url", "Pterodactyl Panel URL", "Operator-owned HTTPS address for the Pterodactyl Panel.", "Hosting support", "string", "ORINOCO_PTERODACTYL_URL", "", allow_empty=True),
    SettingDefinition("modules.hosting_support", "Hosting support", "Enable customer-authorised Pterodactyl support.", "Modules", "boolean", "ENABLE_HOSTING_SUPPORT", False),
    SettingDefinition("modules.game_server_status", "Game server status", "Enable approved Minecraft Java status checks.", "Modules", "boolean", "ENABLE_GAME_SERVER_STATUS", False),
    SettingDefinition("system.timezone", "Server timezone", "Timezone used for scheduled tasks and local-time display.", "General", "string", "TIMEZONE", "Europe/London", choices=("Europe/London", "Europe/Dublin", "Europe/Paris", "Europe/Berlin", "UTC", "America/New_York", "America/Los_Angeles", "Asia/Tokyo", "Australia/Sydney"), allow_custom_choices=True),
    SettingDefinition("backups.enabled", "Automatic encrypted backups", "Enable Orinoco daily encrypted backup scheduler.", "Backups", "boolean", "ORINOCO_BACKUP_ENABLED", False),
    SettingDefinition("backups.time", "Daily backup time", "Local time for daily backup in 24-hour HH:MM format.", "Backups", "string", "ORINOCO_BACKUP_TIME", "03:00"),
    SettingDefinition("backups.retention_days", "Local backup retention", "Number of days to keep completed local backups.", "Backups", "integer", "ORINOCO_BACKUP_RETENTION_DAYS", 14, 1, 365),
    SettingDefinition("backups.s3_endpoint", "S3-compatible endpoint", "Optional HTTPS endpoint for encrypted off-site backups.", "Backups", "string", "ORINOCO_BACKUP_S3_ENDPOINT", "", allow_empty=True),
    SettingDefinition("backups.s3_bucket", "S3 bucket", "Private object-storage bucket for encrypted backups.", "Backups", "string", "ORINOCO_BACKUP_S3_BUCKET", "", allow_empty=True),
    SettingDefinition("backups.s3_region", "S3 region", "Object-storage region name.", "Backups", "string", "ORINOCO_BACKUP_S3_REGION", "us-east-1", choices=("us-east-1", "us-west-2", "eu-west-1", "eu-west-2", "eu-central-1", "ap-southeast-1", "ap-northeast-1", "auto"), allow_custom_choices=True),
    SettingDefinition("backups.s3_prefix", "S3 object prefix", "Folder-like prefix used for encrypted backup objects.", "Backups", "string", "ORINOCO_BACKUP_S3_PREFIX", "orinoco"),
    SettingDefinition("limits.user_document_quota_bytes", "Private document storage quota", "Maximum bytes stored in each user private document library.", "Limits & quotas", "integer", "ORINOCO_USER_DOCUMENT_QUOTA_BYTES", 52428800, 1048576, 1073741824),
    SettingDefinition("limits.user_document_quota_files", "Private document file limit", "Maximum number of files in each user private library.", "Limits & quotas", "integer", "ORINOCO_USER_DOCUMENT_QUOTA_FILES", 20, 1, 1000),
    SettingDefinition("limits.shared_document_quota_bytes", "Shared document storage quota", "Maximum bytes stored in the shared document library.", "Limits & quotas", "integer", "ORINOCO_SHARED_DOCUMENT_QUOTA_BYTES", 209715200, 1048576, 5368709120),
    SettingDefinition("limits.shared_document_quota_files", "Shared document file limit", "Maximum number of files in the shared document library.", "Limits & quotas", "integer", "ORINOCO_SHARED_DOCUMENT_QUOTA_FILES", 50, 1, 1000),
    SettingDefinition("limits.max_request_body_bytes", "Maximum request size", "Maximum HTTP request body size in bytes.", "Limits & quotas", "integer", "ORINOCO_MAX_REQUEST_BODY_BYTES", 12582912, 1024, 104857600),
    SettingDefinition("limits.chat_requests_per_minute", "Chat requests per minute", "Maximum chat submissions per user in a rolling minute.", "Limits & quotas", "integer", "ORINOCO_CHAT_REQUESTS_PER_MINUTE", 10, 1, 120),
    SettingDefinition("limits.max_pending_generations", "Maximum queued generations", "Maximum additional chat generations allowed to wait behind the active generation.", "Limits & quotas", "integer", "ORINOCO_MAX_PENDING_GENERATIONS", 8, 0, 32),
    SettingDefinition("limits.max_memories_per_user", "Memories per user", "Maximum saved personal memories allowed per account.", "Limits & quotas", "integer", "ORINOCO_MAX_MEMORIES_PER_USER", 100, 1, 1000),
    SettingDefinition("security.cookie_secure", "Secure session cookies", "Require the Secure flag on session cookies; keep enabled for HTTPS deployments.", "Security", "boolean", "ORINOCO_COOKIE_SECURE", True),
    SettingDefinition("security.trusted_proxy_ips", "Trusted reverse proxies", "Comma-separated trusted proxy IP addresses or narrow CIDR ranges.", "Security", "string", "ORINOCO_TRUSTED_PROXY_IPS", "", allow_empty=True, max_length=512),
    SettingDefinition("discord.ack_message", "Processing acknowledgement", "Message sent while Orinoco starts working on a Discord request.", "Discord", "string", "ORINOCO_DISCORD_ACK_MESSAGE", "👋 Got it! I'm working on your question now. Just a moment!"),
    SettingDefinition("discord.queued_message", "Queued acknowledgement", "Message sent when a Discord request is waiting in the generation queue.", "Discord", "string", "ORINOCO_DISCORD_QUEUED_MESSAGE", "👋 Got it! Your question is queued and Orinoco will work on it as soon as the current request finishes."),
    SettingDefinition("discord.error_message", "Discord error message", "Safe user-facing message shown when a Discord request cannot be completed.", "Discord", "string", "ORINOCO_DISCORD_ERROR_MESSAGE", "Sorry, I couldn't complete that request. Please try again in a little while."),
    SettingDefinition("discord.ack_delay_seconds", "Discord acknowledgement delay", "Delay before sending a processing acknowledgement, in whole seconds.", "Discord", "integer", "ORINOCO_DISCORD_ACK_DELAY_SECONDS", 2, 1, 10),
    SettingDefinition("privacy.auto_save_memories", "Automatic memory saving", "Save useful, non-sensitive memories from chats when each user allows it.", "Privacy & memory", "boolean", "AUTO_SAVE_MEMORIES", True),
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
        return value
    if not isinstance(value, str):
        raise ValueError(f"{setting.title} must be text.")
    value = value.strip()
    if not value and setting.allow_empty:
        return ""
    if not value or len(value) > setting.max_length:
        raise ValueError(f"{setting.title} must contain between 1 and {setting.max_length} characters.")
    if setting.key == "research.searxng_url":
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("SearXNG URL must be a valid HTTP or HTTPS service address without credentials or query parameters.")
    if setting.key == "hosting.panel_url" and value:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Pterodactyl Panel URL must be a valid HTTPS address without credentials or query parameters.")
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
    if setting.key == "security.trusted_proxy_ips" and value:
        entries = [item.strip() for item in value.split(",")]
        if not entries or any(not item for item in entries):
            raise ValueError("Trusted proxies must be a comma-separated list of IP addresses or CIDR ranges.")
        for item in entries:
            try:
                network = ipaddress.ip_network(item, strict=False)
            except ValueError as exc:
                raise ValueError("Trusted proxy entries must be valid IP addresses or CIDR ranges.") from exc
            minimum_prefix = 24 if network.version == 4 else 64
            if network.prefixlen < minimum_prefix:
                raise ValueError("Trusted proxy ranges must be /24 or narrower for IPv4 and /64 or narrower for IPv6.")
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
