from __future__ import annotations

import pytest

from orinoco import host_worker_signer_release as release
from orinoco_host_worker_signer import __version__ as signer_version


def test_signer_release_manifest_fails_closed_until_digest_is_pinned(monkeypatch):
    monkeypatch.setattr(release, "_ARCHIVE_SHA256", None)
    manifest = release.host_worker_signer_release_manifest()
    assert manifest["component_id"] == "host-worker-signer"
    assert manifest["version"] == signer_version == "0.1.0"
    assert manifest["available"] is False
    assert manifest["sha256"] is None
    assert release.build_host_worker_signer_install_script(app_uid=1000, app_gid=2000) is None


def test_signer_install_script_is_version_and_digest_pinned(monkeypatch):
    monkeypatch.setattr(release, "_ARCHIVE_SHA256", "a" * 64)
    script = release.build_host_worker_signer_install_script(app_uid=1001, app_gid=2001)
    assert script is not None
    assert "host-worker-signer-v0.1.0" in script
    assert "a" * 64 in script
    assert "APP_UID='1001'" in script
    assert "APP_GID='2001'" in script
    assert "sha256sum --check --status" in script
    assert "sudo bash" in script
    assert "root-key.pem" not in script


@pytest.mark.parametrize("uid,gid", [(0, 2000), (1000, 0), (True, 2000), (1000, False), (-1, 2000)])
def test_signer_install_script_rejects_invalid_app_ids(monkeypatch, uid, gid):
    monkeypatch.setattr(release, "_ARCHIVE_SHA256", "b" * 64)
    with pytest.raises(ValueError):
        release.build_host_worker_signer_install_script(app_uid=uid, app_gid=gid)
