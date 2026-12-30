"""Trusted release metadata and administrator-visible Host Worker installer generation.

The release checksum is deliberately empty until an independent worker release has
been built, reviewed and its SHA-256 digest copied into this application manifest.
The web process only generates text; it never downloads or executes host installers.
"""
from __future__ import annotations

import re

from orinoco_host_worker import __version__ as _WORKER_VERSION

_RELEASE_VERSION = _WORKER_VERSION
_RELEASE_TAG = f"host-worker-v{_RELEASE_VERSION}"
_ARCHIVE_NAME = f"orinoco-host-worker-v{_RELEASE_VERSION}.tar.gz"
_ARCHIVE_URL = (
    "https://github.com/lcswolf/orinoco-ai/releases/download/"
    f"{_RELEASE_TAG}/{_ARCHIVE_NAME}"
)
# Populate only after the independent release workflow has published and verified
# this exact archive. A missing digest keeps script generation disabled.
_ARCHIVE_SHA256: str | None = None
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def host_worker_release_manifest() -> dict[str, object]:
    """Return trusted, non-secret release metadata for the administrator UI."""
    verified = isinstance(_ARCHIVE_SHA256, str) and bool(
        _SHA256_PATTERN.fullmatch(_ARCHIVE_SHA256)
    )
    return {
        "component_id": "host-worker",
        "version": _RELEASE_VERSION,
        "release_tag": _RELEASE_TAG,
        "archive_name": _ARCHIVE_NAME,
        "archive_url": _ARCHIVE_URL,
        "sha256": _ARCHIVE_SHA256 if verified else None,
        "supported_platforms": ["ubuntu-24.04-x86_64"],
        "available": verified,
        "installation_boundary": "administrator-runs-on-target-host",
    }


def build_host_worker_install_script() -> str | None:
    """Build a fixed, version-pinned installer script only for a verified release."""
    manifest = host_worker_release_manifest()
    digest = manifest["sha256"]
    if manifest["available"] is not True or not isinstance(digest, str):
        return None

    # Values are constants from this reviewed module, never request parameters.
    return f"""#!/usr/bin/env bash
set -Eeuo pipefail

readonly VERSION='{_RELEASE_VERSION}'
readonly ARCHIVE_NAME='{_ARCHIVE_NAME}'
readonly ARCHIVE_URL='{_ARCHIVE_URL}'
readonly EXPECTED_SHA256='{digest}'

fail() {{ printf 'Orinoco Host Worker: %s\\n' "$1" >&2; exit 1; }}
[[ "$(id -u)" -ne 0 ]] || fail "run this bootstrap as your normal administrator account, not from a root shell."
[[ -f /etc/os-release ]] || fail "cannot identify this operating system."
# shellcheck disable=SC1091
. /etc/os-release
[[ "${{ID:-}}" == "ubuntu" && "${{VERSION_ID:-}}" == "24.04" ]] || fail "this release supports Ubuntu 24.04 only."
[[ "$(uname -m)" == "x86_64" ]] || fail "this release supports x86_64 only."
for tool in curl tar sha256sum sudo; do command -v "$tool" >/dev/null 2>&1 || fail "required tool missing: $tool"; done

work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
archive="$work_dir/$ARCHIVE_NAME"
curl --proto '=https' --proto-redir '=https' --tlsv1.2 --fail --show-error --location --output "$archive" "$ARCHIVE_URL"
printf '%s  %s\\n' "$EXPECTED_SHA256" "$archive" | sha256sum --check --status || fail "download checksum does not match the pinned release."
tar --extract --gzip --file "$archive" --directory "$work_dir" --no-same-owner
[[ -f "$work_dir/host-worker/scripts/install-host-worker.sh" ]] || fail "verified archive has an unexpected layout."
printf 'Verified Orinoco Host Worker v%s. The next step installs a least-privilege system service on this host.\\n' "$VERSION"
sudo bash "$work_dir/host-worker/scripts/install-host-worker.sh"
"""
