"""Database-backed startup gate for the optional Discord worker."""

from __future__ import annotations


def discord_worker_startup_status() -> str:
    """Return a non-secret status using Orinoco's active setting and credential store."""
    from orinoco.db import get_database_path, initialise_database
    from orinoco.discord.credentials import discord_bot_token_configured
    from orinoco.runtime_settings import get_runtime_setting

    # The worker starts after the web process, but initialise defensively so
    # first boot and recovery starts do not depend on a pre-existing DB file.
    initialise_database(get_database_path())
    if not bool(get_runtime_setting("modules.discord")):
        return "disabled"
    if not discord_bot_token_configured():
        return "missing_credential"
    return "enabled"


def main() -> int:
    """Print only a fixed startup state; never expose credential material."""
    status = discord_worker_startup_status()
    print(status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
