#!/bin/sh
set -eu

case "${ENABLE_DISCORD:-false}" in
    true|TRUE|True|1|yes|YES|on|ON) ;;
    *) echo "Discord text worker disabled; no Discord dependency or gateway is started."; exit 0 ;;
esac

if [ -z "${DISCORD_TOKEN:-}" ]; then
    echo "Discord is enabled but DISCORD_TOKEN is blank; worker is not started." >&2
    exit 0
fi

LOCK_FILE="/opt/orinoco/requirements-discord.lock"
DATA_DIR="/home/container/data"
VENV_DIR="$DATA_DIR/discord-venv"
MARKER="$DATA_DIR/.discord-dependencies.sha256"

if [ ! -f "$LOCK_FILE" ]; then
    echo "ERROR: optional Discord dependency lock is missing from the image." >&2
    exit 1
fi

mkdir -p "$DATA_DIR"
LOCK_HASH="$(sha256sum "$LOCK_FILE" | awk '{print $1}')"
CURRENT_HASH=""
if [ -f "$MARKER" ]; then
    CURRENT_HASH="$(cat "$MARKER")"
fi

if [ ! -x "$VENV_DIR/bin/python" ] || [ "$CURRENT_HASH" != "$LOCK_HASH" ]; then
    echo "Preparing the optional hash-locked Discord text-worker environment."
    rm -rf "$VENV_DIR"
    python -m venv --system-site-packages "$VENV_DIR"
    "$VENV_DIR/bin/python" -m pip install --no-cache-dir --require-hashes -r "$LOCK_FILE"
    printf '%s\n' "$LOCK_HASH" > "$MARKER.tmp"
    mv "$MARKER.tmp" "$MARKER"
fi

export PYTHONPATH="/opt/orinoco"
exec "$VENV_DIR/bin/python" -m orinoco.discord.worker
