import hashlib
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.database import get_conn


def create_operator(client, username="operator-one"):
    response = client.post(
        "/api/users",
        json={
            "username": username,
            "display_name": "Operator One",
            "role": "OPERATOR",
            "password": "operator-password-2026",
        },
    )
    assert response.status_code == 201
    return response.json()["id_user"]


def login(client, username, password):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    if response.status_code == 200:
        client.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})
    return response


def test_unauthenticated_api_and_html_are_protected(client):
    client.cookies.clear()
    response = client.get("/api/barang")
    assert response.status_code == 401
    page = client.get("/", follow_redirects=False)
    assert page.status_code == 302 and page.headers["location"] == "/login"


def test_login_is_generic_throttled_and_cookie_is_http_only(client):
    responses = [
        client.post("/api/auth/login", json={"username": "test-admin", "password": "wrong"})
        for _ in range(5)
    ]
    assert all(response.status_code == 401 for response in responses)
    assert responses[0].json()["detail"] == "Username atau password tidak valid."
    assert client.post(
        "/api/auth/login", json={"username": "test-admin", "password": "wrong"}
    ).status_code == 429

    success = login(client, "test-admin", "test-password-2026")
    assert success.status_code == 429


def test_successful_login_cookie_flags_and_logout_revocation(client):
    client.cookies.clear()
    response = login(client, "test-admin", "test-password-2026")
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert "csrf_token" in response.json()

    assert client.get("/api/auth/me").status_code == 200
    logout_response = client.post("/api/auth/logout")
    assert logout_response.status_code == 200
    assert client.get("/api/barang").status_code == 401


def test_csrf_required_for_mutating_endpoints(client):
    response = client.post(
        "/api/barang",
        json={"nama_barang": "Gula", "jumlah_stok": 4, "batas_minimum": 2},
        headers={"X-CSRF-Token": "invalid"},
    )
    assert response.status_code == 403


def test_expired_session_is_revoked(client):
    token = client.cookies.get("inventra_session")
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with get_conn() as conn:
        conn.execute(
            "UPDATE auth_sessions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE token_hash = ?",
            (token_hash,),
        )
    assert client.get("/api/barang").status_code == 401


def test_operator_permissions_and_last_admin_protection(client):
    admin_id = client.get("/api/users").json()[0]["id_user"]
    response = client.patch(f"/api/users/{admin_id}", json={"is_active": False})
    assert response.status_code == 409

    operator_id = create_operator(client)
    with TestClient(client.app) as operator_client:
        response = login(operator_client, "operator-one", "operator-password-2026")
        assert response.status_code == 200
        assert operator_client.get("/api/users").status_code == 403
        assert operator_client.post(
            "/api/auth/change-password",
            json={
                "current_password": "operator-password-2026",
                "new_password": "operator-updated-2026",
            },
        ).status_code == 200
        item = operator_client.post(
            "/api/barang",
            json={"nama_barang": "Beras", "jumlah_stok": 5, "batas_minimum": 2},
        )
        assert item.status_code == 201
        assert operator_client.delete(f"/api/barang/{item.json()['id_barang']}").status_code == 403

        assert client.patch(f"/api/users/{operator_id}", json={"is_active": False}).status_code == 200
        assert operator_client.get("/api/barang").status_code == 401


def test_initial_password_must_be_changed_before_using_inventory(client):
    created = client.post(
        "/api/users",
        json={
            "username": "new-operator",
            "display_name": "New Operator",
            "role": "OPERATOR",
            "password": "initial-password-2026",
        },
    )
    assert created.status_code == 201
    with TestClient(client.app) as new_client:
        assert login(new_client, "new-operator", "initial-password-2026").status_code == 200
        assert new_client.get("/api/barang").status_code == 403
        changed = new_client.post(
            "/api/auth/change-password",
            json={"current_password": "initial-password-2026", "new_password": "changed-password-2026"},
        )
        assert changed.status_code == 200
        assert new_client.get("/api/barang").status_code == 200


def test_user_password_minimum_is_eight_and_hash_is_not_returned(client):
    invalid = client.post(
        "/api/users",
        json={
            "username": "short-pass",
            "display_name": "Short Password",
            "role": "OPERATOR",
            "password": "1234567",
        },
    )
    assert invalid.status_code == 422

    created = client.post(
        "/api/users",
        json={
            "username": "eight-char",
            "display_name": "Eight Character",
            "role": "OPERATOR",
            "password": "12345678",
        },
    )
    assert created.status_code == 201
    assert "password" not in created.json() and "password_hash" not in created.json()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT password_hash FROM app_users WHERE username = 'eight-char'"
        ).fetchone()
    assert row["password_hash"] != "12345678"
    assert row["password_hash"].startswith("$argon2id$")


def test_delete_user_is_soft_audited_and_cannot_delete_self(client):
    operator_id = create_operator(client, "delete-target")
    admin_id = client.get("/api/auth/me").json()["id_user"]
    self_delete = client.delete(f"/api/users/{admin_id}")
    assert self_delete.status_code == 409

    deleted = client.delete(f"/api/users/{operator_id}")
    assert deleted.status_code == 204
    with get_conn() as conn:
        target = conn.execute(
            "SELECT username, is_active, deleted_at FROM app_users WHERE id_user = ?",
            (operator_id,),
        ).fetchone()
        event = conn.execute(
            "SELECT id_user, username, action, entity_id, target_username, created_at "
            "FROM audit_events WHERE action = 'user_delete'"
        ).fetchone()
    assert target["username"] == "delete-target"
    assert target["is_active"] == 0 and target["deleted_at"]
    assert event["username"] == "test-admin"
    assert event["target_username"] == "delete-target"
    assert event["entity_id"] == str(operator_id) and event["created_at"]
    assert event["id_user"] != operator_id
    assert client.delete(f"/api/users/{operator_id}").status_code == 409
    assert client.post(
        f"/api/users/{operator_id}/reset-password",
        json={"new_password": "reset-pass-123"},
    ).status_code == 409


def test_cooldown_status_uses_utc_attempt_history_and_expires(client):
    for _ in range(5):
        response = client.post(
            "/api/auth/login",
            json={"username": "test-admin", "password": "wrong"},
        )
        assert response.status_code == 401

    throttled = client.post(
        "/api/auth/login",
        json={"username": "test-admin", "password": "wrong"},
    )
    assert throttled.status_code == 429
    assert throttled.json()["can_attempt"] is False
    assert throttled.json()["retry_after_seconds"] > 0
    assert int(throttled.headers["retry-after"]) == throttled.json()["retry_after_seconds"]
    assert client.get(
        "/api/auth/login-status",
        params={"username": "test-admin"},
        headers={"Date": "Wed, 01 Jan 2000 00:00:00 GMT"},
    ).json()["can_attempt"] is False
    with TestClient(client.app) as restarted_client:
        persisted = restarted_client.get(
            "/api/auth/login-status", params={"username": "test-admin"}
        )
        assert persisted.status_code == 200 and persisted.json()["can_attempt"] is False

    with get_conn() as conn:
        expired = (datetime.now(timezone.utc) - timedelta(minutes=16)).isoformat(timespec="seconds")
        conn.execute("UPDATE login_attempts SET attempted_at = ? WHERE succeeded = 0", (expired,))

    with TestClient(client.app) as restarted_client:
        status = restarted_client.get(
            "/api/auth/login-status", params={"username": "test-admin"}
        )
        assert status.status_code == 200
        assert status.json() == {"can_attempt": True, "retry_after_seconds": 0}
        assert login(restarted_client, "test-admin", "test-password-2026").status_code == 200

    with get_conn() as conn:
        audit_failures = conn.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action = 'login' AND result = 'failed'"
        ).fetchone()[0]
    assert audit_failures == 5


def test_login_failures_cannot_be_bypassed_by_changing_username(client):
    for index in range(5):
        response = client.post(
            "/api/auth/login",
            json={"username": f"unknown-{index}", "password": "wrong"},
        )
        assert response.status_code == 401

    locked = client.post(
        "/api/auth/login",
        json={"username": "test-admin", "password": "test-password-2026"},
    )
    assert locked.status_code == 429
    assert locked.json()["retry_after_seconds"] > 0


def test_inactive_account_message_and_reactivation_clear_account_cooldown(client):
    operator_id = create_operator(client, "reactivate-me")
    client.patch(f"/api/users/{operator_id}", json={"is_active": False})
    inactive = client.post(
        "/api/auth/login",
        json={"username": "reactivate-me", "password": "operator-password-2026"},
    )
    assert inactive.status_code == 403
    assert inactive.json()["detail"] == "Akun tidak aktif. Hubungi administrator."

    client.patch(f"/api/users/{operator_id}", json={"is_active": True})
    with TestClient(client.app) as reactivated_client:
        success = login(
            reactivated_client, "reactivate-me", "operator-password-2026"
        )
    assert success.status_code == 200

