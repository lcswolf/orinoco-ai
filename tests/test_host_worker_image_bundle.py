"""Regression checks for the Host Worker package shipped in the unified image."""

from pathlib import Path


def test_docker_image_contains_complete_host_worker_download_bundle():
    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / "docker" / "Dockerfile").read_text(encoding="utf-8")

    required_fragments = (
        "COPY orinoco_host_worker/ /opt/orinoco/share/host-worker/orinoco_host_worker/",
        "COPY deploy/host-worker/ /opt/orinoco/share/host-worker/deploy/host-worker/",
        "COPY scripts/install-host-worker.sh scripts/test-host-worker-recovery.sh scripts/uninstall-host-worker.sh /opt/orinoco/share/host-worker/scripts/",
        "tar -czf /opt/orinoco/share/orinoco-host-worker-bundle.tar.gz -C /opt/orinoco/share host-worker",
    )
    for fragment in required_fragments:
        assert fragment in dockerfile

    for relative_path in (
        "orinoco_host_worker/worker.py",
        "orinoco_host_worker/resources.py",
        "deploy/host-worker/orinoco-host-worker.service",
        "deploy/host-worker/orinoco-host-worker.timer",
        "scripts/install-host-worker.sh",
        "scripts/test-host-worker-recovery.sh",
        "scripts/uninstall-host-worker.sh",
    ):
        assert (root / relative_path).is_file()


def test_admin_diagnostics_links_to_authenticated_host_worker_download():
    root = Path(__file__).resolve().parents[1]
    html = (root / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'href="/api/admin/host-worker/bundle"' in html
    assert 'id="host-worker-bundle-download"' in html
