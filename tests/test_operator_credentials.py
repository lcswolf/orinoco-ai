"""Encrypted operator integration credential storage and Admin API tests."""

from __future__ import annotations

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest

from orinoco.db import CURRENT_SCHEMA_VERSION, create_user, get_operator_credential, initialise_database
from orinoco.main import app
from orinoco.operator_credentials import (
    get_operator_secret,
    operator_secret_configured,
    remove_operator_secret,
)


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_operator_credentials_are_encrypted_and_environment_fallback_is_preserved(tmp_path, monkeypatch):
    database = tmp_path / "operator-credentials.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    master_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", master_key)
    monkeypatch.setenv("PASTEBIN_API_KEY", "legacy-pastebin-value")
    initialise_database(database)
    admin = create_user(
        "credentialadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    from orinoco.backups import generate_key
    from orinoco.operator_credentials import save_operator_secret

    backup_key = generate_key()
    save_operator_secret(
        "backup_key",
        backup_key,
        updated_by_user_id=admin.id,
        database_path=database,
    )
    save_operator_secret(
        "pastebin_api_key",
        "new-pastebin-secret-value",
        updated_by_user_id=admin.id,
        database_path=database,
    )
    save_operator_secret(
        "whmcs_api_identifier",
        "example-whmcs-identifier",
        updated_by_user_id=admin.id,
        database_path=database,
    )
    save_operator_secret(
        "whmcs_api_secret",
        "example-whmcs-secret",
        updated_by_user_id=admin.id,
        database_path=database,
    )
    save_operator_secret(
        "pterodactyl_application_api_key",
        "ptla_example_application_key",
        updated_by_user_id=admin.id,
        database_path=database,
    )
    record = get_operator_credential("pastebin_api_key", database_path=database)
    assert record is not None
    assert "new-pastebin-secret-value" not in record["encrypted_value"]
    assert get_operator_secret("pastebin_api_key", database_path=database) == "new-pastebin-secret-value"
    assert operator_secret_configured("pastebin_api_key", database_path=database)
    assert operator_secret_configured("backup_key", database_path=database)
    app_key_record = get_operator_credential("pterodactyl_application_api_key", database_path=database)
    assert app_key_record is not None
    assert "ptla_example_application_key" not in app_key_record["encrypted_value"]
    assert get_operator_secret("pterodactyl_application_api_key", database_path=database) == "ptla_example_application_key"
    for name, value in (
        ("whmcs_api_identifier", "example-whmcs-identifier"),
        ("whmcs_api_secret", "example-whmcs-secret"),
    ):
        record = get_operator_credential(name, database_path=database)
        assert record is not None
        assert value not in record["encrypted_value"]
        assert get_operator_secret(name, database_path=database) == value

    monkeypatch.delenv("ORINOCO_HOSTING_ENCRYPTION_KEY")
    assert not operator_secret_configured("pastebin_api_key", database_path=database)
    from orinoco.backups import BackupError, _backup_key

    with pytest.raises(BackupError, match="cannot be decrypted"):
        _backup_key()
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", master_key)

    assert remove_operator_secret("backup_key", database_path=database)
    assert remove_operator_secret("pastebin_api_key", database_path=database)
    assert get_operator_secret("pastebin_api_key", database_path=database) == "legacy-pastebin-value"


def test_admin_can_save_read_status_and_remove_write_only_credentials(tmp_path, monkeypatch):
    database = tmp_path / "operator-credentials-api.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    initialise_database(database)
    create_user(
        "credentialadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "credentialadmin", "a-long-admin-password-123")
        before = client.get("/api/admin/credentials")
        assert before.status_code == 200
        assert before.json()["master_encryption_key_configured"] is True
        assert before.json()["pastebin_api_key_configured"] is False
        assert before.json()["whmcs_api_identifier_configured"] is False
        assert before.json()["whmcs_api_secret_configured"] is False
        assert before.json()["pterodactyl_application_api_key_configured"] is False

        saved = client.put(
            "/api/admin/credentials",
            headers={"X-CSRF-Token": _csrf(client)},
            json={
                "pastebin_api_key": "test-pastebin-api-key",
                "whmcs_api_identifier": "test-whmcs-identifier",
                "whmcs_api_secret": "test-whmcs-secret",
                "pterodactyl_application_api_key": "ptla_test_application_key",
            },
        )
        assert saved.status_code == 200
        assert saved.json()["saved"] == [
            "pastebin_api_key", "pterodactyl_application_api_key", "whmcs_api_identifier", "whmcs_api_secret"
        ]
        assert "test-pastebin-api-key" not in saved.text
        assert "test-whmcs-identifier" not in saved.text
        assert "test-whmcs-secret" not in saved.text
        assert "ptla_test_application_key" not in saved.text

        after = client.get("/api/admin/credentials")
        assert after.json()["pastebin_api_key_configured"] is True
        assert after.json()["whmcs_api_identifier_configured"] is True
        assert after.json()["whmcs_api_secret_configured"] is True
        assert after.json()["pterodactyl_application_api_key_configured"] is True
        assert "test-pastebin-api-key" not in after.text
        assert "test-whmcs-identifier" not in after.text
        assert "test-whmcs-secret" not in after.text
        assert "ptla_test_application_key" not in after.text

        removed = client.delete(
            "/api/admin/credentials/pastebin_api_key",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert removed.status_code == 200
        assert removed.json()["removed"] is True
        final_status = client.get("/api/admin/credentials").json()
        assert final_status["pastebin_api_key_configured"] is False
        assert final_status["whmcs_api_identifier_configured"] is True
        assert final_status["whmcs_api_secret_configured"] is True

        for name in ("whmcs_api_identifier", "whmcs_api_secret"):
            removed = client.delete(
                f"/api/admin/credentials/{name}",
                headers={"X-CSRF-Token": _csrf(client)},
            )
            assert removed.status_code == 200


def test_admin_can_set_up_persistent_encryption_key_without_environment_variable(tmp_path, monkeypatch):
    database = tmp_path / "ui-encryption-setup" / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.delenv("ORINOCO_HOSTING_ENCRYPTION_KEY", raising=False)
    initialise_database(database)
    create_user("credentialadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "credentialadmin", "a-long-admin-password-123")
        before = client.get("/api/admin/credentials")
        assert before.status_code == 200
        assert before.json()["master_encryption_key_configured"] is False
        assert before.json()["master_encryption_key_persistent"] is False

        setup = client.post(
            "/api/admin/credentials/encryption/setup",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert setup.status_code == 200
        assert setup.json() == {"configured": True, "created": True, "restart_required": False}

        key_file = database.parent / ".orinoco-credential-encryption.key"
        assert key_file.is_file()
        assert key_file.stat().st_mode & 0o777 == 0o600
        key_bytes = key_file.read_bytes()
        assert len(key_bytes) == 44

        saved = client.put(
            "/api/admin/credentials",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"pterodactyl_application_api_key": "ptla_test_application_key"},
        )
        assert saved.status_code == 200

        after = client.get("/api/admin/credentials")
        assert after.json()["master_encryption_key_configured"] is True
        assert after.json()["master_encryption_key_persistent"] is True
        assert after.json()["pterodactyl_application_api_key_configured"] is True

    from orinoco.hosting.credentials import ensure_master_encryption_key
    assert ensure_master_encryption_key(database_path=database) is False
    assert key_file.read_bytes() == key_bytes


def test_encryption_key_diagnostics_identify_invalid_file_without_falling_back(tmp_path, monkeypatch):
    from orinoco.hosting.credentials import master_encryption_key_status

    database = tmp_path / "diagnostics" / "orinoco.sqlite3"
    database.parent.mkdir(parents=True)
    (database.parent / ".orinoco-credential-encryption.key").write_bytes(b"not-a-fernet-key")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))

    status = master_encryption_key_status(database_path=database)

    assert status == {
        "usable": False,
        "persistent": False,
        "key_file_status": "invalid",
        "environment_key_status": "valid",
        "selected_key_source": "file",
        "file_and_environment_match": None,
    }


def test_encryption_key_diagnostics_report_mismatched_valid_keys(tmp_path, monkeypatch):
    from orinoco.hosting.credentials import master_encryption_key_status

    database = tmp_path / "diagnostics" / "orinoco.sqlite3"
    database.parent.mkdir(parents=True)
    file_key = Fernet.generate_key()
    environment_key = Fernet.generate_key()
    (database.parent / ".orinoco-credential-encryption.key").write_bytes(file_key)
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", environment_key.decode("ascii"))

    status = master_encryption_key_status(database_path=database)

    assert status["usable"] is True
    assert status["persistent"] is True
    assert status["key_file_status"] == "valid"
    assert status["environment_key_status"] == "valid"
    assert status["selected_key_source"] == "file"
    assert status["file_and_environment_match"] is False
    assert file_key.decode("ascii") not in repr(status)
    assert environment_key.decode("ascii") not in repr(status)


def test_admin_credential_status_remains_available_for_invalid_key_file(tmp_path, monkeypatch):
    database = tmp_path / "invalid-key-api" / "orinoco.sqlite3"
    database.parent.mkdir(parents=True)
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    (database.parent / ".orinoco-credential-encryption.key").write_bytes(b"invalid-key")
    initialise_database(database)
    create_user(
        "credentialadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "credentialadmin", "a-long-admin-password-123")
        status = client.get("/api/admin/credentials")
        modules = client.get("/api/admin/modules")

    assert status.status_code == 200
    assert status.json()["master_encryption_key_configured"] is False
    assert status.json()["master_encryption_key_persistent"] is False
    assert status.json()["master_encryption_key_diagnostics"]["key_file_status"] == "invalid"
    assert status.json()["master_encryption_key_diagnostics"]["environment_key_status"] == "valid"
    assert modules.status_code == 200


def test_legacy_environment_encryption_key_is_migrated_without_rotation(tmp_path, monkeypatch):
    database = tmp_path / "legacy-migration" / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    legacy_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", legacy_key)
    initialise_database(database)
    create_user("credentialadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "credentialadmin", "a-long-admin-password-123")
        response = client.post(
            "/api/admin/credentials/encryption/setup",
            headers={"X-CSRF-Token": _csrf(client)},
        )
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert (database.parent / ".orinoco-credential-encryption.key").read_text() == legacy_key


def test_operator_credential_api_requires_admin_and_csrf(tmp_path, monkeypatch):
    database = tmp_path / "operator-credentials-permissions.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    initialise_database(database)
    create_user("ordinarycredentialuser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.get("/api/admin/credentials")
        _sign_in(client, "ordinarycredentialuser", "a-long-user-password-456")
        ordinary = client.get("/api/admin/credentials")
        no_csrf = client.put(
            "/api/admin/credentials",
            json={"pastebin_api_key": "test-pastebin-api-key"},
        )

    assert anonymous.status_code in {401, 403}
    assert ordinary.status_code == 403
    assert no_csrf.status_code == 403


def test_hosting_module_reports_needs_configuration_without_operator_application_key(tmp_path, monkeypatch):
    from orinoco.runtime_settings import load_runtime_settings, reset_runtime_settings

    database = tmp_path / "hosting-module-readiness.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv(
        "ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii")
    )
    monkeypatch.delenv("ORINOCO_PTERODACTYL_APPLICATION_API_KEY", raising=False)
    initialise_database(database)
    reset_runtime_settings()
    load_runtime_settings(database_path=database)
    create_user(
        "hostingmoduleadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    try:
        with TestClient(app, base_url="https://testserver") as client:
            _sign_in(client, "hostingmoduleadmin", "a-long-admin-password-123")
            response = client.get("/api/admin/modules")
        assert response.status_code == 200
        hosting = next(
            item for item in response.json()["modules"]
            if item["name"] == "Pterodactyl hosting support"
        )
        assert hosting["state"] == "needs_configuration"
    finally:
        reset_runtime_settings()


def test_pterodactyl_application_credential_requires_application_key_prefix(tmp_path):
    from orinoco.operator_credentials import save_operator_secret

    with pytest.raises(ValueError, match="Application API key beginning with ptla_"):
        save_operator_secret(
            "pterodactyl_application_api_key",
            "ptlc_customer_key_value",
            updated_by_user_id=1,
            database_path=tmp_path / "credentials.sqlite3",
        )


def test_operator_credential_rejects_unknown_names_and_missing_master_key(tmp_path, monkeypatch):
    database = tmp_path / "operator-credentials-invalid.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.delenv("ORINOCO_HOSTING_ENCRYPTION_KEY", raising=False)
    initialise_database(database)
    admin = create_user(
        "credentialadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    from orinoco.operator_credentials import save_operator_secret

    with pytest.raises(ValueError, match="Unknown operator credential"):
        save_operator_secret(
            "arbitrary_name",
            "secret",
            updated_by_user_id=admin.id,
            database_path=database,
        )
    with pytest.raises(RuntimeError, match="encryption is not configured"):
        save_operator_secret(
            "pastebin_api_key",
            "secret",
            updated_by_user_id=admin.id,
            database_path=database,
        )
    with pytest.raises(ValueError, match="decode to exactly 32 bytes"):
        save_operator_secret(
            "backup_key",
            "c2hvcnQ=",
            updated_by_user_id=admin.id,
            database_path=database,
        )


def test_schema_v15_upgrade_adds_operator_credentials_and_discord_guests_without_losing_accounts(tmp_path):
    """The additive migrations preserve users and add service tables."""
    from orinoco.db import CURRENT_SCHEMA_VERSION, get_user_by_id

    database = tmp_path / "schema-upgrade.sqlite3"
    initialise_database(database)
    admin = create_user(
        "migrationadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )
    import sqlite3

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE discord_guest_conversations")
        connection.execute("DROP TABLE discord_guest_accounts")
        connection.execute("DROP TABLE operator_credentials")
        connection.execute("PRAGMA user_version = 15")

    initialise_database(database)
    assert CURRENT_SCHEMA_VERSION == 32
    assert get_user_by_id(admin.id, database_path=database).username == "migrationadmin"
    with sqlite3.connect(database) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "operator_credentials" in tables
    assert "discord_guest_accounts" in tables
    assert "discord_guest_conversations" in tables



def test_whmcs_catalogue_test_route_is_admin_and_csrf_protected(tmp_path, monkeypatch):
    database = tmp_path / "whmcs-admin-route.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    initialise_database(database)
    create_user(
        "whmcsadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )
    create_user(
        "whmcsuser",
        "a-long-user-password-456",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.post("/api/admin/business/whmcs/test")
        _sign_in(client, "whmcsuser", "a-long-user-password-456")
        ordinary = client.post(
            "/api/admin/business/whmcs/test",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        client.post("/api/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
        _sign_in(client, "whmcsadmin", "a-long-admin-password-123")
        no_csrf = client.post("/api/admin/business/whmcs/test")
        missing_credentials = client.post(
            "/api/admin/business/whmcs/test",
            headers={"X-CSRF-Token": _csrf(client)},
        )

    assert anonymous.status_code in {401, 403}
    assert ordinary.status_code == 403
    assert no_csrf.status_code == 403
    assert missing_credentials.status_code == 503
    assert "Save both WHMCS API credentials" in missing_credentials.json()["detail"]

def test_customer_credential_encryption_requires_operator_master_key(monkeypatch):
    from orinoco.hosting.credentials import (
        HostingCredentialConfigurationError,
        encrypt_client_token,
    )

    monkeypatch.delenv("ORINOCO_HOSTING_ENCRYPTION_KEY", raising=False)
    with pytest.raises(HostingCredentialConfigurationError, match="not configured"):
        encrypt_client_token("ptlc-example-customer-key")

