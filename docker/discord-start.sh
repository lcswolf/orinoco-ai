#!/bin/sh
set -eu

# The admin database setting and encrypted credential store are authoritative.
# Legacy environment variables remain supported through Orinoco's migration fallbacks.
export PYTHONPATH="/opt/orinoco${PYTHONPATH:+:$PYTHONPATH}"
STARTUP_STATUS="$(python -m orinoco.discord.startup)"
case "$STARTUP_STATUS" in
    enabled) ;;
    disabled)
        echo "Discord text worker disabled in Orinoco settings; no gateway is started."
        exit 0
        ;;
    missing_credential)
        echo "Discord is enabled but no bot token is configured in Orinoco admin credentials." >&2
        exit 0
        ;;
    *)
        echo "ERROR: Discord startup check returned an unexpected state." >&2
        exit 1
        ;;
esac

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
