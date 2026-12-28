#!/usr/bin/env python3
"""Verify a downloaded Pterodactyl Wings release against GitHub asset metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any


class ReleaseVerificationError(ValueError):
    """Release metadata or downloaded Wings binary failed verification."""


def expected_asset_sha256(metadata: object, *, version: str, asset_name: str) -> str:
    """Extract one exact asset digest from the matching immutable release tag."""
    if not isinstance(metadata, dict):
        raise ReleaseVerificationError("GitHub release metadata is not an object.")
    if metadata.get("tag_name") != f"v{version}":
        raise ReleaseVerificationError("GitHub release tag does not match the pinned Wings version.")
    assets = metadata.get("assets")
    if not isinstance(assets, list):
        raise ReleaseVerificationError("GitHub release metadata has no valid assets list.")
    matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == asset_name]
    if len(matches) != 1:
        raise ReleaseVerificationError("GitHub release does not contain exactly one matching architecture asset.")
    digest = matches[0].get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ReleaseVerificationError("GitHub release asset has no trusted SHA-256 digest; refusing installation.")
    return digest.removeprefix("sha256:")


def verify_asset(metadata_path: Path, binary_path: Path, *, version: str, asset_name: str) -> str:
    """Verify the binary bytes and return the authenticated expected SHA-256."""
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseVerificationError("GitHub release metadata could not be read safely.") from exc
    expected = expected_asset_sha256(metadata, version=version, asset_name=asset_name)
    digest = hashlib.sha256()
    try:
        with binary_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ReleaseVerificationError("Downloaded Wings asset could not be read.") from exc
    actual = digest.hexdigest()
    if actual != expected:
        raise ReleaseVerificationError("Downloaded Wings SHA-256 does not match GitHub release metadata.")
    return actual


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Pinned Wings version without the leading v")
    parser.add_argument("--asset", required=True, help="Exact GitHub release asset name")
    parser.add_argument("--metadata", required=True, type=Path)
    parser.add_argument("--binary", required=True, type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+\\.[0-9]+\\.[0-9]+", args.version):
        parser.error("version must be an exact semantic version such as 1.13.6")
    try:
        digest = verify_asset(args.metadata, args.binary, version=args.version, asset_name=args.asset)
    except ReleaseVerificationError as exc:
        print(f"[wings-release-verifier] ERROR: {exc}", file=sys.stderr)
        return 1
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
