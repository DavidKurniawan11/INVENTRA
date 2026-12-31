import pytest
from fastapi.testclient import TestClient

from app.security import hash_password

TEST_USERNAME = "test-admin"
TEST_PASSWORD = "test-password-2026"
TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("INVENTRA_DB", str(tmp_path / "test.db"))
    from app.database import get_conn
    from app.main import app

    with TestClient(app) as test_client:
        now = "2026-01-01T00:00:00+00:00"
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO app_users
                    (username, display_name, password_hash, role, is_active,
                     must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, 'ADMIN', 1, 0, ?, ?)
                """,
                (TEST_USERNAME, "Test Administrator", TEST_PASSWORD_HASH, now, now),
            )
        response = test_client.post(
            "/api/auth/login",
            json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
        )
        assert response.status_code == 200
        test_client.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})
        yield test_client
