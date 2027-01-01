"""Tests for version-pinned Host Worker release metadata and script generation."""

import subprocess

from orinoco import host_worker_release
from orinoco_host_worker import __version__ as worker_version


def test_release_manifest_fails_closed_until_a_verified_digest_is_configured():
    manifest = host_worker_release.host_worker_release_manifest()

    assert manifest["component_id"] == "host-worker"
    assert manifest["version"] == worker_version == "0.3.0"
    assert manifest["available"] is False
    assert manifest["sha256"] is None
    assert manifest["supported_platforms"] == ["ubuntu-24.04-x86_64"]
    assert host_worker_release.build_host_worker_install_script() is None


def test_generated_script_is_version_pinned_checksum_verified_and_runs_only_on_target(monkeypatch):
    digest = "a" * 64
    monkeypatch.setattr(host_worker_release, "_ARCHIVE_SHA256", digest)

    manifest = host_worker_release.host_worker_release_manifest()
    script = host_worker_release.build_host_worker_install_script()

    assert manifest["available"] is True
    assert manifest["sha256"] == digest
    assert "host-worker-v0.3.0" in script
    assert digest in script
    assert "sha256sum --check" in script
    assert "sudo bash" in script
    assert "run this bootstrap as your normal administrator account" in script
    assert "curl --proto '=https' --proto-redir '=https' --tlsv1.2" in script
    assert "docker.sock" not in script
    assert "systemctl restart" not in script
    syntax = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True, check=False)
    assert syntax.returncode == 0, syntax.stderr
