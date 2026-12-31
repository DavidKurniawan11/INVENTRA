"""Administrator-only user and audit management endpoints."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, Query, Request

from .database import audit_event, get_conn
from .schemas import PasswordReset, UserCreate, UserUpdate
from .security import hash_password, require_roles, revoke_user_sessions, utc_timestamp

router = APIRouter(tags=["users"])


def _public_user(row: sqlite3.Row) -> dict:
    return {
        "id_user": row["id_user"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "must_change_password": bool(row["must_change_password"]),
        "deleted_at": row["deleted_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("/api/users")
def list_users(request: Request):
    require_roles(request, "ADMIN")
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id_user, username, display_name, role, is_active,
                   must_change_password, deleted_at, created_at, updated_at
            FROM app_users ORDER BY username COLLATE NOCASE
            """
        ).fetchall()
    return [_public_user(row) for row in rows]


@router.post("/api/users", status_code=201)
def create_user(data: UserCreate, request: Request):
    actor = require_roles(request, "ADMIN")
    now = utc_timestamp()
    try:
        with get_conn() as conn:
            cursor = conn.execute(
                """
                INSERT INTO app_users
                    (username, display_name, password_hash, role, is_active,
                     must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (data.username, data.display_name, hash_password(data.password), data.role.value, now, now),
            )
            id_user = cursor.lastrowid
            audit_event(
                conn, id_user=actor["id_user"], username=actor["username"],
                action="user_create", entity_type="user", entity_id=id_user,
            )
            row = conn.execute(
                """
                SELECT id_user, username, display_name, role, is_active,
                       must_change_password, deleted_at, created_at, updated_at
                FROM app_users WHERE id_user = ?
                """,
                (id_user,),
            ).fetchone()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "Username sudah digunakan.") from exc
    return _public_user(row)


@router.patch("/api/users/{id_user}")
def update_user(id_user: int, data: UserUpdate, request: Request):
    actor = require_roles(request, "ADMIN")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Tidak ada data pengguna yang diubah.")

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM app_users WHERE id_user = ?", (id_user,)).fetchone()
        if existing is None:
            raise HTTPException(404, "Pengguna tidak ditemukan.")
        if existing["deleted_at"] is not None:
            raise HTTPException(409, "Pengguna yang telah dihapus tidak dapat diubah.")
        if "username" in changes:
            duplicate = conn.execute(
                "SELECT 1 FROM app_users WHERE username = ? COLLATE NOCASE AND id_user != ?",
                (changes["username"], id_user),
            ).fetchone()
            if duplicate:
                raise HTTPException(409, "Username sudah digunakan.")
        new_role = changes.get("role", existing["role"])
        if hasattr(new_role, "value"):
            new_role = new_role.value
        new_active = int(changes.get("is_active", existing["is_active"]))
        is_last_admin = (
            existing["role"] == "ADMIN"
            and existing["is_active"]
            and (new_role != "ADMIN" or not new_active)
        )
        if is_last_admin:
            active_admins = conn.execute(
                "SELECT COUNT(*) FROM app_users WHERE role = 'ADMIN' AND is_active = 1"
            ).fetchone()[0]
            if active_admins <= 1:
                raise HTTPException(409, "Administrator aktif terakhir tidak dapat dinonaktifkan atau diturunkan rolenya.")

        updates: dict[str, object] = {}
        for key in ("username", "display_name"):
            if key in changes:
                updates[key] = changes[key]
        if "role" in changes:
            updates["role"] = new_role
        if "is_active" in changes:
            updates["is_active"] = new_active
            if new_active and not existing["is_active"]:
                updates["login_attempts_reset_at"] = utc_timestamp()
        assignments = ", ".join(f"{key} = ?" for key in updates)
        conn.execute(
            f"UPDATE app_users SET {assignments}, updated_at = ? WHERE id_user = ?",
            (*updates.values(), utc_timestamp(), id_user),
        )
        if new_role != existing["role"] or new_active != existing["is_active"]:
            revoke_user_sessions(conn, id_user)
        action = (
            "user_role_change" if new_role != existing["role"]
            else "user_status_change" if new_active != existing["is_active"]
            else "user_update"
        )
        audit_event(
            conn, id_user=actor["id_user"], username=actor["username"],
            action=action, entity_type="user", entity_id=id_user,
        )
        row = conn.execute(
            """
            SELECT id_user, username, display_name, role, is_active,
                   must_change_password, deleted_at, created_at, updated_at
            FROM app_users WHERE id_user = ?
            """,
            (id_user,),
        ).fetchone()
    return _public_user(row)


@router.delete("/api/users/{id_user}", status_code=204)
def delete_user(id_user: int, request: Request):
    actor = require_roles(request, "ADMIN")
    if actor["id_user"] == id_user:
        raise HTTPException(409, "Administrator tidak dapat menghapus akunnya sendiri.")

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        target = conn.execute(
            "SELECT id_user, username, role, is_active, deleted_at FROM app_users WHERE id_user = ?",
            (id_user,),
        ).fetchone()
        if target is None:
            raise HTTPException(404, "Pengguna tidak ditemukan.")
        if target["deleted_at"] is not None:
            raise HTTPException(409, "Pengguna sudah dihapus.")
        if target["role"] == "ADMIN" and target["is_active"]:
            active_admins = conn.execute(
                "SELECT COUNT(*) FROM app_users WHERE role = 'ADMIN' AND is_active = 1 AND deleted_at IS NULL"
            ).fetchone()[0]
            if active_admins <= 1:
                raise HTTPException(409, "Administrator aktif terakhir tidak dapat dihapus.")

        deleted_at = utc_timestamp()
        conn.execute(
            """
            UPDATE app_users
            SET is_active = 0, deleted_at = ?, updated_at = ?
            WHERE id_user = ?
            """,
            (deleted_at, deleted_at, id_user),
        )
        revoke_user_sessions(conn, id_user)
        audit_event(
            conn,
            id_user=actor["id_user"],
            username=actor["username"],
            action="user_delete",
            entity_type="user",
            entity_id=id_user,
            target_username=target["username"],
        )
    return None


@router.post("/api/users/{id_user}/reset-password")
def reset_user_password(id_user: int, data: PasswordReset, request: Request):
    actor = require_roles(request, "ADMIN")
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT username, deleted_at FROM app_users WHERE id_user = ?",
            (id_user,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Pengguna tidak ditemukan.")
        if row["deleted_at"] is not None:
            raise HTTPException(409, "Pengguna yang telah dihapus tidak dapat diubah.")
        conn.execute(
            """
            UPDATE app_users SET password_hash = ?, must_change_password = 1, updated_at = ?
            WHERE id_user = ?
            """,
            (hash_password(data.new_password), utc_timestamp(), id_user),
        )
        revoke_user_sessions(conn, id_user)
        audit_event(
            conn, id_user=actor["id_user"], username=actor["username"],
            action="password_reset", entity_type="user", entity_id=id_user,
        )
    return {"detail": "Password direset. Pengguna harus menggantinya saat login berikutnya."}


@router.get("/api/audit-events")
def list_audit_events(
    request: Request,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=500),
):
    require_roles(request, "ADMIN")
    with get_conn() as conn:
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            rows = conn.execute(
                """
                SELECT id_event, id_user, username, action, entity_type, entity_id,
                       target_username, result, created_at
                FROM audit_events
                WHERE username LIKE ? OR target_username LIKE ? OR action LIKE ?
                   OR entity_type LIKE ? OR entity_id LIKE ?
                ORDER BY id_event DESC LIMIT ?
                """,
                (pattern, pattern, pattern, pattern, pattern, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id_event, id_user, username, action, entity_type, entity_id,
                       target_username, result, created_at
                FROM audit_events ORDER BY id_event DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [dict(row) for row in rows]
