"""Login, session, and self-service account endpoints."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from .database import audit_event, get_conn
from .schemas import LoginRequest, PasswordChange, ProfileUpdate
from .security import (
    SESSION_COOKIE,
    SESSION_SECONDS,
    current_user,
    hash_password,
    hash_token,
    new_session_values,
    revoke_user_sessions,
    session_cookie_secure,
    utc_now,
    utc_timestamp,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_FAILURE_LIMIT = 5


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _as_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _login_wait_seconds(conn, username: str, ip_address: str, now: datetime, reset_at: str | None = None) -> int:
    cutoff = now - LOGIN_WINDOW
    if reset_at:
        cutoff = max(cutoff, _as_utc(reset_at))
    cutoff_text = utc_timestamp(cutoff)
    buckets = (
        (
            """
            SELECT attempted_at FROM login_attempts
            WHERE username = ? COLLATE NOCASE AND ip_address = ?
              AND succeeded = 0 AND attempted_at >= ?
            ORDER BY attempted_at
            """,
            (username, ip_address, cutoff_text),
        ),
        (
            """
            SELECT attempted_at FROM login_attempts
            WHERE username = ? COLLATE NOCASE
              AND succeeded = 0 AND attempted_at >= ?
            ORDER BY attempted_at
            """,
            (username, cutoff_text),
        ),
        (
            """
            SELECT attempted_at FROM login_attempts
            WHERE ip_address = ? AND succeeded = 0 AND attempted_at >= ?
            ORDER BY attempted_at
            """,
            (ip_address, utc_timestamp(now - LOGIN_WINDOW)),
        ),
    )
    remaining = 0
    for sql, params in buckets:
        attempts = conn.execute(sql, params).fetchall()
        if len(attempts) >= LOGIN_FAILURE_LIMIT:
            expires_at = _as_utc(attempts[0]["attempted_at"]) + LOGIN_WINDOW
            remaining = max(remaining, math.ceil((expires_at - now).total_seconds()))
    return max(0, remaining)


@router.get("/bootstrap-status")
def bootstrap_status():
    with get_conn() as conn:
        admins = conn.execute(
            "SELECT COUNT(*) FROM app_users WHERE role = 'ADMIN' AND is_active = 1"
        ).fetchone()[0]
    return {"admin_configured": admins > 0}


@router.get("/login-status")
def login_status(request: Request, username: str = Query(default="", max_length=40)):
    now = utc_now()
    with get_conn() as conn:
        user = conn.execute(
            "SELECT login_attempts_reset_at FROM app_users WHERE username = ? COLLATE NOCASE",
            (username.strip().lower(),),
        ).fetchone()
        remaining = _login_wait_seconds(
            conn,
            username.strip().lower(),
            _client_ip(request),
            now,
            user["login_attempts_reset_at"] if user else None,
        )
    return {"can_attempt": remaining == 0, "retry_after_seconds": remaining}


@router.post("/login")
def login(data: LoginRequest, request: Request):
    username = data.username.strip().lower()
    ip_address = _client_ip(request)
    now = utc_now()
    now_text = utc_timestamp(now)
    result: str | None = None
    retry_after = 0
    user_data = None
    token = csrf_token = expires_at = None

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (utc_timestamp(now - timedelta(days=1)),))
        row = conn.execute(
            "SELECT * FROM app_users WHERE username = ? COLLATE NOCASE",
            (username,),
        ).fetchone()
        retry_after = _login_wait_seconds(
            conn,
            username,
            ip_address,
            now,
            row["login_attempts_reset_at"] if row else None,
        )
        if retry_after:
            audit_event(
                conn, id_user=None, username=username, action="login",
                entity_type="session", result="throttled",
            )
            result = "throttled"
        else:
            password_ok = verify_password(row["password_hash"] if row else None, data.password)
            if row is None or not password_ok:
                conn.execute(
                    """
                    INSERT INTO login_attempts (username, ip_address, succeeded, attempted_at)
                    VALUES (?, ?, 0, ?)
                    """,
                    (username, ip_address, now_text),
                )
                audit_event(
                    conn, id_user=row["id_user"] if row else None, username=username,
                    action="login", entity_type="session", result="failed",
                )
                result = "invalid"
            elif not row["is_active"]:
                audit_event(
                    conn, id_user=row["id_user"], username=row["username"],
                    action="login", entity_type="session", result="inactive",
                )
                result = "inactive"
            else:
                token, csrf_token, expires_at = new_session_values()
                token_hash = hash_token(token)
                conn.execute(
                    """
                    INSERT INTO auth_sessions (token_hash, id_user, csrf_token, created_at, expires_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (token_hash, row["id_user"], csrf_token, now_text, expires_at),
                )
                conn.execute(
                    """
                    DELETE FROM login_attempts
                    WHERE username = ? COLLATE NOCASE AND succeeded = 0
                    """,
                    (username,),
                )
                conn.execute(
                    """
                    INSERT INTO login_attempts (username, ip_address, succeeded, attempted_at)
                    VALUES (?, ?, 1, ?)
                    """,
                    (username, ip_address, now_text),
                )
                audit_event(
                    conn, id_user=row["id_user"], username=row["username"],
                    action="login", entity_type="session", result="success",
                )
                user_data = {
                    "id_user": row["id_user"],
                    "username": row["username"],
                    "display_name": row["display_name"],
                    "role": row["role"],
                    "must_change_password": bool(row["must_change_password"]),
                }

    if result == "throttled":
        return JSONResponse(
            {
                "detail": "Terlalu banyak percobaan login.",
                "retry_after_seconds": retry_after,
                "can_attempt": False,
            },
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )
    if result == "inactive":
        raise HTTPException(403, "Akun tidak aktif. Hubungi administrator.")
    if result == "invalid" or user_data is None or token is None or csrf_token is None:
        raise HTTPException(401, "Username atau password tidak valid.")

    response = JSONResponse({"user": user_data, "csrf_token": csrf_token})
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        secure=session_cookie_secure() or request.url.scheme == "https",
        samesite="lax",
        path="/",
    )
    return response


@router.get("/me")
def me(request: Request):
    user = current_user(request)
    return {
        "id_user": user["id_user"],
        "username": user["username"],
        "display_name": user["display_name"],
        "role": user["role"],
        "must_change_password": user["must_change_password"],
        "csrf_token": user["csrf_token"],
    }


@router.post("/logout")
def logout(request: Request, response: Response):
    user = current_user(request)
    token_hash = user["token_hash"]
    with get_conn() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="logout", entity_type="session", result="success",
        )
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=session_cookie_secure() or request.url.scheme == "https",
        samesite="lax",
    )
    return {"detail": "Sesi berhasil diakhiri."}


@router.post("/change-password")
def change_password(data: PasswordChange, request: Request):
    user = current_user(request)
    token_hash = user["token_hash"]
    error = False
    with get_conn() as conn:
        row = conn.execute(
            "SELECT password_hash FROM app_users WHERE id_user = ?",
            (user["id_user"],),
        ).fetchone()
        if row is None or not verify_password(row["password_hash"] if row else None, data.current_password):
            audit_event(
                conn, id_user=user["id_user"], username=user["username"],
                action="password_change", entity_type="user", entity_id=user["id_user"], result="failed",
            )
            error = True
        else:
            conn.execute(
                """
                UPDATE app_users SET password_hash = ?, must_change_password = 0, updated_at = ?
                WHERE id_user = ?
                """,
                (hash_password(data.new_password), utc_timestamp(), user["id_user"]),
            )
            revoke_user_sessions(conn, user["id_user"], except_hash=token_hash)
            audit_event(
                conn, id_user=user["id_user"], username=user["username"],
                action="password_change", entity_type="user", entity_id=user["id_user"], result="success",
            )
    if error:
        raise HTTPException(400, "Password saat ini tidak sesuai.")
    return {"detail": "Password berhasil diperbarui.", "must_change_password": False}


@router.patch("/profile")
def update_profile(data: ProfileUpdate, request: Request):
    user = current_user(request)
    with get_conn() as conn:
        conn.execute(
            "UPDATE app_users SET display_name = ?, updated_at = ? WHERE id_user = ?",
            (data.display_name, utc_timestamp(), user["id_user"]),
        )
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="profile_update", entity_type="user", entity_id=user["id_user"], result="success",
        )
    return {"display_name": data.display_name}
