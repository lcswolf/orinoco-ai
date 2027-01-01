from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_worker_mtls_caddy_site_uses_separate_loopback_listener():
    browser = (ROOT / "deploy/caddy/Caddyfile.example").read_text(encoding="utf-8")
    worker = (ROOT / "deploy/caddy/host-worker.Caddyfile.example").read_text(encoding="utf-8")
    assert "{$ORINOCO_HOST_WORKER_DOMAIN}" not in browser
    assert "mode require_and_verify" in worker
    assert "trusted_ca_cert_file" in worker
    assert "verifier revocation" in worker
    assert "mode crl_only" in worker
    assert "signature_validation_mode verify" in worker
    assert "predefined_crl_strict true" in worker
    assert "update_interval 1m" in worker
    assert "crl_file {$ORINOCO_HOST_WORKER_PUBLIC_CRL}" in worker
    assert "trusted_signature_cert_file {$ORINOCO_HOST_WORKER_INTERMEDIATE_CERT}" in worker
    assert "caddy-revocation-validator v1.1.0" in worker
    assert "https://127.0.0.1:8082" in worker
    assert "tls_client_auth" in worker
    assert "tls_trust_pool file" in worker
    assert "orinoco-host-worker-proxy.internal" in worker
    assert "{http.request.tls.client.fingerprint}" in worker
    assert "{http.request.tls.client.san.uris.0}" in worker
    for header in (
        "X-Orinoco-Worker-Client-Verify",
        "X-Orinoco-Worker-Cert-Fingerprint",
        "X-Orinoco-Worker-Cert-URI",
    ):
        assert f"header_up -{header}" in browser


def test_worker_heartbeat_is_denied_on_browser_listener_and_only_allowed_on_authenticated_optional_listener():
    nginx = (ROOT / "deploy/nginx/orinoco.conf.example").read_text(encoding="utf-8")
    browser = nginx.split("server {", 1)[1]
    assert "listen 127.0.0.1:8081;" in browser
    assert "8082" not in browser
    assert "location = /api/host-worker/v1/heartbeat" in browser
    assert "location = /api/host-worker/v1/renew" in browser
    assert browser.count("return 404;") >= 2

    worker = (ROOT / "deploy/nginx/host-worker.conf.example").read_text(encoding="utf-8")
    assert "listen 127.0.0.1:8082 ssl;" in worker
    assert "ssl_verify_client on;" in worker
    assert 'if ($ssl_client_s_dn != "CN=orinoco-caddy-proxy")' in worker
    assert "set_real_ip_from 127.0.0.1;" in worker
    assert "real_ip_header X-Forwarded-For;" in worker
    assert "location = /api/host-worker/v1/heartbeat" in worker
    assert "location = /api/host-worker/v1/renew" in worker
    assert "application revalidates the current certificate and signer CRL" in worker
    assert 'location / {\n        return 404;' in worker
    assert "X-Orinoco-Worker-Client-Verify $http_x_orinoco_worker_client_verify" in worker
