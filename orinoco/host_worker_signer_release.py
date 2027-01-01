"""Pinned release metadata for the separately versioned Host Worker signer."""
from __future__ import annotations

import re

from orinoco_host_worker_signer import __version__ as _SIGNER_PACKAGE_VERSION

_SIGNER_VERSION = _SIGNER_PACKAGE_VERSION
_SIGNER_TAG = f"host-worker-signer-v{_SIGNER_VERSION}"
_ARCHIVE_NAME = f"orinoco-host-worker-signer-v{_SIGNER_VERSION}.tar.gz"
_ARCHIVE_URL = (
    "https://github.com/lcswolf/orinoco-ai/releases/download/"
    f"{_SIGNER_TAG}/{_ARCHIVE_NAME}"
)
# Set only after the independent signer release workflow publishes this exact
# archive and its digest is verified from the release artifact.
_ARCHIVE_SHA256: str | None = None
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def host_worker_signer_release_manifest() -> dict[str, object]:
    verified = isinstance(_ARCHIVE_SHA256, str) and bool(_SHA256_PATTERN.fullmatch(_ARCHIVE_SHA256))
    return {
        "component_id": "host-worker-signer",
        "version": _SIGNER_VERSION,
        "release_tag": _SIGNER_TAG,
        "archive_name": _ARCHIVE_NAME,
        "archive_url": _ARCHIVE_URL,
        "sha256": _ARCHIVE_SHA256 if verified else None,
        "supported_platforms": ["ubuntu-24.04-x86_64"],
        "available": verified,
        "installation_boundary": "administrator-runs-on-orinoco-host",
        "root_key_boundary": "offline-operator-workstation",
    }


def build_host_worker_signer_install_script(*, app_uid: int, app_gid: int) -> str | None:
    manifest = host_worker_signer_release_manifest()
    digest = manifest["sha256"]
    if manifest["available"] is not True or not isinstance(digest, str):
        return None
    for value, label in ((app_uid, "app UID"), (app_gid, "app GID")):
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 2**31 - 1:
            raise ValueError(f"{label} must be a positive numeric identifier")
    return f"""#!/usr/bin/env bash
set -Eeuo pipefail

readonly VERSION='{_SIGNER_VERSION}'
readonly ARCHIVE_NAME='{_ARCHIVE_NAME}'
readonly ARCHIVE_URL='{_ARCHIVE_URL}'
readonly EXPECTED_SHA256='{digest}'
readonly APP_UID='{app_uid}'
readonly APP_GID='{app_gid}'

fail() {{ printf 'Orinoco Host Worker signer: %s\n' "$1" >&2; exit 1; }}
[[ "$(id -u)" -ne 0 ]] || fail "run this bootstrap from a normal administrator account, not a root shell."
for tool in curl sha256sum tar sudo; do command -v "$tool" >/dev/null 2>&1 || fail "required tool missing: $tool"; done
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
archive="$work_dir/$ARCHIVE_NAME"
curl --proto '=https' --proto-redir '=https' --tlsv1.2 --fail --show-error --location --output "$archive" "$ARCHIVE_URL"
printf '%s  %s\n' "$EXPECTED_SHA256" "$archive" | sha256sum --check --status || fail "signer release archive checksum mismatch."
tar --extract --gzip --file "$archive" --directory "$work_dir" --no-same-owner
readonly release_dir="$work_dir/orinoco-host-worker-signer-v$VERSION"
[[ -f "$release_dir/install-host-worker-signer.sh" ]] || fail "verified archive has an unexpected layout."
sudo bash "$release_dir/install-host-worker-signer.sh" "$APP_UID" "$APP_GID"
"""
