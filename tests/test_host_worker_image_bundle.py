"""Regression checks for the separately released Host Worker package boundary."""

from pathlib import Path


def test_docker_image_does_not_include_host_worker_sources_or_installers():
    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / "docker" / "Dockerfile").read_text(encoding="utf-8")

    forbidden_fragments = (
        "COPY orinoco_host_worker/",
        "COPY deploy/host-worker/",
        "scripts/install-host-worker.sh",
        "orinoco-host-worker-bundle.tar.gz",
    )
    for fragment in forbidden_fragments:
        assert fragment not in dockerfile

    for relative_path in (
        "orinoco_host_worker/worker.py",
        "orinoco_host_worker/resources.py",
        "orinoco_host_worker/pairing.py",
        "orinoco_host_worker/heartbeat.py",
        "deploy/host-worker/orinoco-host-worker.service",
        "deploy/host-worker/orinoco-host-worker.timer",
        "scripts/install-host-worker.sh",
        "scripts/test-host-worker-recovery.sh",
        "scripts/uninstall-host-worker.sh",
    ):
        assert (root / relative_path).is_file()


def test_admin_ui_describes_separate_worker_lifecycle_without_in_image_download():
    root = Path(__file__).resolve().parents[1]
    html = (root / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="host-worker-management"' in html
    assert "Prepared:" in html
    assert "Installed:" in html
    assert "Paired:" in html
    assert "Verified:" in html
    assert "/api/admin/host-worker/bundle" not in html


def test_host_worker_has_an_independent_versioned_release_workflow():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github" / "workflows" / "host-worker-release.yml").read_text(encoding="utf-8")
    package, publish = workflow.split("\n  publish:\n", maxsplit=1)
    assert 'tags:\n      - "host-worker-v*"' in workflow
    assert "sha256sum" in package
    assert 'test "$GITHUB_REF_NAME" = "host-worker-v$version"' in package
    assert "contents: read" in package
    assert "contents: write" not in package
    assert "gh release create" not in package
    assert "contents: write" in publish
    assert "gh release create" in publish
    assert "actions/download-artifact@" in publish
    assert "sha256sum --check SHA256SUMS" in publish
