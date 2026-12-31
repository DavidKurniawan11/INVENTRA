"""Create the first administrator interactively; never accepts a password on argv."""
from __future__ import annotations

import getpass
import sqlite3

from .database import get_conn, init_db
from .schemas import UserCreate
from .security import hash_password, utc_timestamp


def main() -> None:
    init_db()
    username = input("Username admin: ").strip().lower()
    display_name = input("Nama tampilan: ").strip()
    password = getpass.getpass("Password awal (minimal 12 karakter): ")
    confirmation = getpass.getpass("Ulangi password awal: ")
    if len(password) < 12:
        raise SystemExit("Password harus memiliki minimal 12 karakter.")
    if password != confirmation:
        raise SystemExit("Password tidak sama.")
    try:
        account = UserCreate(
            username=username,
            display_name=display_name,
            role="ADMIN",
            password=password,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    now = utc_timestamp()
    try:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT COUNT(*) FROM app_users WHERE role = 'ADMIN' AND is_active = 1"
            ).fetchone()[0]
            if existing:
                raise SystemExit("Administrator aktif sudah tersedia; gunakan halaman Manajemen Pengguna.")
            conn.execute(
                """
                INSERT INTO app_users
                    (username, display_name, password_hash, role, is_active,
                     must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, 'ADMIN', 1, 1, ?, ?)
                """,
                (account.username, account.display_name, hash_password(password), now, now),
            )
            from .database import audit_event

            audit_event(
                conn, id_user=None, username=account.username,
                action="bootstrap_admin_create", entity_type="user", result="success",
            )
    except sqlite3.IntegrityError as exc:
        raise SystemExit("Username sudah digunakan.") from exc
    print("Administrator dibuat. Login lalu ganti password awal sebelum menggunakan INVENTRA.")


if __name__ == "__main__":
    main()
