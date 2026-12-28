from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_admin_ui_generates_one_time_worker_pairing_instructions_without_command_line_secret():
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")
    markup = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")

    assert 'host.status === "pending_pairing"' in script
    assert '/api/admin/host-workers/' in script
    assert '"/pairing-token"' in script
    assert 'ttl_seconds: 300' in script
    assert "window.location.protocol !== \"https:\"" in script
    assert "--pair" in script
    assert "--orinoco-url " in script
    assert "--ca-fingerprint " in script
    assert "sudo -u orinoco-worker env PYTHONPATH=/opt/orinoco-host-worker" in script
    assert "One-time pairing token" in script
    assert "The token is not part of the command or shell history" in script
    assert "Generate pairing token" in script
    assert "host-worker-ca-state" in markup
    assert "host-worker-refresh" in markup
