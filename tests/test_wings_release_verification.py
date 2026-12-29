"""Tests for version-pinned Wings release asset integrity verification."""

from __future__ import annotations

import hashlib
import json
import runpy
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
VERIFIER = runpy.run_path(str(ROOT / "scripts" / "verify-wings-release.py"))
ReleaseVerificationError = VERIFIER["ReleaseVerificationError"]
expected_asset_sha256 = VERIFIER["expected_asset_sha256"]
verify_asset = VERIFIER["verify_asset"]


def release_metadata(version: str, asset_name: str, digest: str | None) -> dict[str, object]:
    return {
        "tag_name": f"v{version}",
        "assets": [{"name": asset_name, "digest": digest}],
    }


def test_wings_release_digest_is_selected_by_exact_tag_and_architecture_asset():
    payload = release_metadata("1.13.6", "wings_linux_amd64", "sha256:" + "a" * 64)
    assert expected_asset_sha256(
        payload, version="1.13.6", asset_name="wings_linux_amd64"
    ) == "a" * 64


@pytest.mark.parametrize(
    "payload,version,asset",
    [
        (release_metadata("1.13.5", "wings_linux_amd64", "sha256:" + "a" * 64), "1.13.6", "wings_linux_amd64"),
        (release_metadata("1.13.6", "wings_linux_arm64", "sha256:" + "a" * 64), "1.13.6", "wings_linux_amd64"),
        (release_metadata("1.13.6", "wings_linux_amd64", None), "1.13.6", "wings_linux_amd64"),
        (release_metadata("1.13.6", "wings_linux_amd64", "sha256:bad"), "1.13.6", "wings_linux_amd64"),
        ({"tag_name": "v1.13.6", "assets": []}, "1.13.6", "wings_linux_amd64"),
    ],
)
def test_wings_release_metadata_fails_closed(payload, version, asset):
    with pytest.raises(ReleaseVerificationError):
        expected_asset_sha256(payload, version=version, asset_name=asset)


def test_duplicate_wings_asset_metadata_is_rejected():
    payload = {
        "tag_name": "v1.13.6",
        "assets": [
            {"name": "wings_linux_amd64", "digest": "sha256:" + "a" * 64},
            {"name": "wings_linux_amd64", "digest": "sha256:" + "b" * 64},
        ],
    }
    with pytest.raises(ReleaseVerificationError, match="exactly one"):
        expected_asset_sha256(payload, version="1.13.6", asset_name="wings_linux_amd64")


def test_wings_asset_bytes_must_match_github_release_digest(tmp_path):
    binary = tmp_path / "wings_linux_amd64"
    binary.write_bytes(b"trusted test binary")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    metadata = tmp_path / "release.json"
    metadata.write_text(
        json.dumps(release_metadata("1.13.6", "wings_linux_amd64", "sha256:" + digest)),
        encoding="utf-8",
    )
    assert verify_asset(metadata, binary, version="1.13.6", asset_name="wings_linux_amd64") == digest

    binary.write_bytes(b"tampered binary")
    with pytest.raises(ReleaseVerificationError, match="does not match"):
        verify_asset(metadata, binary, version="1.13.6", asset_name="wings_linux_amd64")


def test_updater_verifies_pinned_asset_before_stopping_or_replacing_wings():
    script = (ROOT / "scripts" / "pterodactyl-updater.sh").read_text(encoding="utf-8")
    assert "releases/latest" not in script
    assert "'latest' is not accepted" in script
    assert "verify-wings-release.py" in script
    assert "--confirm-maintenance" in script
    assert "Type MAINTENANCE to continue" in script
    assert script.count("--proto '=https' --proto-redir '=https'") == 2
    assert "timeout 10 docker ps --quiet" in script
    assert script.index("docker ps --quiet") < script.index("Type MAINTENANCE to continue")
    assert script.index("verify-wings-release.py") < script.index("Type MAINTENANCE to continue")
    assert script.index("Type MAINTENANCE to continue") < script.index('systemctl stop "$WINGS_SERVICE"')
    assert script.index("verify-wings-release.py") < script.index('install -m 755 "$tmp" "$WINGS_BIN.new"')


def test_updater_shell_script_has_valid_syntax():
    script = ROOT / "scripts" / "pterodactyl-updater.sh"
    result = subprocess.run(
        ["bash", "-n", str(script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
