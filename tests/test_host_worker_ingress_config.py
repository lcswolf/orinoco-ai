from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_caddy_worker_mtls_is_optional_separate_and_browser_sites_strip_identity_headers():
    caddy = (ROOT / "deploy/caddy/Caddyfile.example").read_text(encoding="utf-8")
    worker_site = (ROOT / "deploy/caddy/host-worker.Caddyfile.example").read_text(encoding="utf-8")
    assert "{$ORINOCO_HOST_WORKER_DOMAIN}" not in caddy
    assert "{$ORINOCO_HOST_WORKER_DOMAIN}" in worker_site
    assert "mode require_and_verify" in worker_site
    assert "trust_pool file" in worker_site
    assert "127.0.0.1:8082" in worker_site
    assert "{http.request.tls.client.fingerprint}" in worker_site
    assert "{http.request.tls.client.san.uris.0}" in worker_site

    for header in (
        "X-Orinoco-Worker-Client-Verify",
        "X-Orinoco-Worker-Cert-Fingerprint",
        "X-Orinoco-Worker-Cert-URI",
    ):
        assert f"header_up -{header}" in caddy


def test_nginx_worker_listener_is_loopback_only_and_browser_listener_denies_heartbeat():
    nginx = (ROOT / "deploy/nginx/orinoco.conf.example").read_text(encoding="utf-8")
    browser_listener = nginx.split("server {", 1)[1].split("# Dedicated loopback-only upstream", 1)[0]
    assert "listen 127.0.0.1:8081;" in browser_listener
    assert "location = /api/host-worker/v1/heartbeat {\n        return 404;" in browser_listener

    worker_listener = nginx.split("# Dedicated loopback-only upstream", 1)[1]
    assert "listen 127.0.0.1:8082;" in worker_listener
    assert "location = /api/host-worker/v1/heartbeat" in worker_listener
    assert 'location / {\n        return 404;' in worker_listener
