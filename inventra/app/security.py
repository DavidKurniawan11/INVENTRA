"""Authentication primitives shared by the API routers."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError
from fastapi import HTTPException, Request

from .database import get_conn

SESSION_COOKIE = "inventra_session"
SESSION_SECONDS = 12 * 60 * 60
PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19_456,
    parallelism=1,
    type=Type.ID,
)
_DUMMY_HASH = PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_timestamp(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat(timespec="seconds")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    return PASSWORD_HASHER.hash(password)


def verify_password(encoded: str | None, password: str) -> bool:
    candidate = encoded or _DUMMY_HASH
    try:
        return PASSWORD_HASHER.verify(candidate, password) and encoded is not None
    except VerificationError:
        return False


def new_session_values() -> tuple[str, str, str]:
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = utc_timestamp(utc_now() + timedelta(seconds=SESSION_SECONDS))
    return token, csrf_token, expires_at


def session_cookie_secure() -> bool:
    return os.environ.get("INVENTRA_COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes"}


def authenticate_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    token_hash = hash_token(token)
    now = utc_timestamp()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT s.token_hash, s.csrf_token, s.expires_at,
                   u.id_user, u.username, u.display_name, u.role,
                   u.is_active, u.must_change_password
            FROM auth_sessions s JOIN app_users u ON u.id_user = s.id_user
            WHERE s.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= now or not row["is_active"]:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))
            return None
        return {
            "id_user": row["id_user"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
            "must_change_password": bool(row["must_change_password"]),
            "csrf_token": row["csrf_token"],
            "token_hash": token_hash,
        }


def current_user(request: Request) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Autentikasi diperlukan.")
    return user


def require_roles(request: Request, *roles: str) -> dict[str, Any]:
    user = current_user(request)
    if roles and user["role"] not in roles:
        raise HTTPException(status_code=403, detail="Anda tidak memiliki izin untuk tindakan ini.")
    return user


def csrf_is_valid(expected: str | None, received: str | None) -> bool:
    return bool(expected and received and hmac.compare_digest(expected, received))


def csrf_token_for(request: Request) -> str:
    user = current_user(request)
    return str(user["csrf_token"])


def revoke_user_sessions(conn: Any, id_user: int, except_hash: str | None = None) -> None:
    if except_hash:
        conn.execute(
            "DELETE FROM auth_sessions WHERE id_user = ? AND token_hash != ?",
            (id_user, except_hash),
        )
    else:
        conn.execute("DELETE FROM auth_sessions WHERE id_user = ?", (id_user,))

