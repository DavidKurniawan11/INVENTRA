"""Lapisan penyimpanan data (SQLite) sesuai Desain Data pada proposal."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone


def db_path() -> str:
    return os.environ.get("INVENTRA_DB", "inventra.db")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def activity_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def local_day_utc_range(day: date | None = None) -> tuple[str, str]:
    local_day = day or datetime.now().astimezone().date()
    start = datetime.combine(local_day, time.min).astimezone(timezone.utc)
    end = datetime.combine(local_day + timedelta(days=1), time.min).astimezone(timezone.utc)
    return start.isoformat(timespec="microseconds"), end.isoformat(timespec="microseconds")


@contextmanager
def get_conn():
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS barang (
    id_barang INTEGER PRIMARY KEY AUTOINCREMENT,
    kode_barang TEXT UNIQUE,
    nama_barang TEXT NOT NULL,
    kategori TEXT,
    satuan TEXT
);
CREATE TABLE IF NOT EXISTS persediaan (
    id_persediaan INTEGER PRIMARY KEY AUTOINCREMENT,
    id_barang INTEGER NOT NULL UNIQUE REFERENCES barang(id_barang) ON DELETE CASCADE,
    jumlah_stok REAL NOT NULL CHECK (jumlah_stok >= 0),
    batas_minimum REAL NOT NULL CHECK (batas_minimum >= 0),
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS riwayat_stok (
    id_riwayat INTEGER PRIMARY KEY AUTOINCREMENT,
    id_barang INTEGER NOT NULL REFERENCES barang(id_barang) ON DELETE CASCADE,
    stok_sebelum REAL,
    stok_sesudah REAL NOT NULL,
    waktu_perubahan TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity_logs (
    id_aktivitas INTEGER PRIMARY KEY AUTOINCREMENT,
    id_riwayat INTEGER UNIQUE REFERENCES riwayat_stok(id_riwayat) ON DELETE SET NULL,
    id_barang INTEGER REFERENCES barang(id_barang) ON DELETE SET NULL,
    nama_barang TEXT NOT NULL,
    satuan TEXT,
    jenis TEXT NOT NULL CHECK (jenis IN (
        'barang_ditambahkan', 'penjualan', 'restok',
        'penyesuaian_stok', 'batas_minimum_diubah'
    )),
    jumlah REAL,
    stok_sebelum REAL,
    stok_sesudah REAL,
    detail TEXT,
    waktu_aktivitas TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_activity_logs_time ON activity_logs(waktu_aktivitas DESC);
CREATE INDEX IF NOT EXISTS idx_activity_logs_type_time ON activity_logs(jenis, waktu_aktivitas DESC);
CREATE TABLE IF NOT EXISTS activity_daily_resets (
    tanggal_lokal TEXT PRIMARY KEY,
    waktu_reset TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hasil_pemeriksaan (
    id_pemeriksaan INTEGER PRIMARY KEY AUTOINCREMENT,
    id_barang INTEGER NOT NULL REFERENCES barang(id_barang) ON DELETE CASCADE,
    status_stok TEXT NOT NULL,
    pesan TEXT,
    waktu_pemeriksaan TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rekomendasi_pengadaan (
    id_rekomendasi INTEGER PRIMARY KEY AUTOINCREMENT,
    id_barang INTEGER NOT NULL REFERENCES barang(id_barang) ON DELETE CASCADE,
    alasan_rekomendasi TEXT NOT NULL,
    jumlah_saran REAL,
    status_rekomendasi TEXT NOT NULL DEFAULT 'menunggu',
    waktu_rekomendasi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id_log INTEGER PRIMARY KEY AUTOINCREMENT,
    aktivitas TEXT NOT NULL,
    waktu_aktivitas TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_users (
    id_user INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('ADMIN', 'OPERATOR')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 1 CHECK (must_change_password IN (0, 1)),
    login_attempts_reset_at TEXT,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    id_user INTEGER NOT NULL REFERENCES app_users(id_user) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(id_user);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_expiry ON auth_sessions(expires_at);
CREATE TABLE IF NOT EXISTS login_attempts (
    id_attempt INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    ip_address TEXT NOT NULL,
    succeeded INTEGER NOT NULL CHECK (succeeded IN (0, 1)),
    attempted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_attempts_key_time
    ON login_attempts(username, ip_address, attempted_at DESC);
CREATE TABLE IF NOT EXISTS audit_events (
    id_event INTEGER PRIMARY KEY AUTOINCREMENT,
    id_user INTEGER REFERENCES app_users(id_user) ON DELETE SET NULL,
    username TEXT,
    action TEXT NOT NULL,
    entity_type TEXT,
    entity_id TEXT,
    target_username TEXT,
    result TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_events_time ON audit_events(created_at DESC);
CREATE TABLE IF NOT EXISTS assistant_conversations (
    id_conversation INTEGER PRIMARY KEY AUTOINCREMENT,
    id_user INTEGER NOT NULL REFERENCES app_users(id_user) ON DELETE CASCADE,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assistant_conversations_user
    ON assistant_conversations(id_user, updated_at DESC);
CREATE TABLE IF NOT EXISTS assistant_messages (
    id_message INTEGER PRIMARY KEY AUTOINCREMENT,
    id_conversation INTEGER NOT NULL REFERENCES assistant_conversations(id_conversation) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assistant_messages_conversation
    ON assistant_messages(id_conversation, id_message);
"""

SCHEMA_VERSION = 2


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        user_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(app_users)")
        }
        if "login_attempts_reset_at" not in user_columns:
            conn.execute("ALTER TABLE app_users ADD COLUMN login_attempts_reset_at TEXT")
        if "deleted_at" not in user_columns:
            conn.execute("ALTER TABLE app_users ADD COLUMN deleted_at TEXT")
        audit_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(audit_events)")
        }
        if "target_username" not in audit_columns:
            conn.execute("ALTER TABLE audit_events ADD COLUMN target_username TEXT")
        conn.execute(
            """
            INSERT OR IGNORE INTO activity_logs (
                id_riwayat, id_barang, nama_barang, satuan, jenis, jumlah,
                stok_sebelum, stok_sesudah, detail, waktu_aktivitas
            )
            SELECT h.id_riwayat, h.id_barang, b.nama_barang, b.satuan,
                   CASE WHEN h.stok_sebelum IS NULL
                        THEN 'barang_ditambahkan' ELSE 'penyesuaian_stok' END,
                   CASE WHEN h.stok_sebelum IS NULL THEN h.stok_sesudah ELSE NULL END,
                   h.stok_sebelum, h.stok_sesudah,
                   CASE WHEN h.stok_sebelum IS NULL
                        THEN 'Stok awal saat barang ditambahkan'
                        ELSE 'Riwayat stok lama; jenis transaksi tidak tersedia' END,
                   h.waktu_perubahan
            FROM riwayat_stok h
            JOIN barang b ON b.id_barang = h.id_barang
            """
        )
        legacy_times = conn.execute(
            "SELECT id_aktivitas, waktu_aktivitas FROM activity_logs"
            " WHERE instr(waktu_aktivitas, '.') = 0"
        ).fetchall()
        for row in legacy_times:
            normalized = datetime.fromisoformat(row["waktu_aktivitas"]).astimezone(
                timezone.utc
            ).isoformat(timespec="microseconds")
            conn.execute(
                "UPDATE activity_logs SET waktu_aktivitas = ? WHERE id_aktivitas = ?",
                (normalized, row["id_aktivitas"]),
            )
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def audit(conn: sqlite3.Connection, aktivitas: str) -> None:
    conn.execute(
        "INSERT INTO audit_logs (aktivitas, waktu_aktivitas) VALUES (?, ?)",
        (aktivitas, now()),
    )


def audit_event(
    conn: sqlite3.Connection,
    *,
    id_user: int | None,
    username: str | None,
    action: str,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
    target_username: str | None = None,
    result: str = "success",
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (
            id_user, username, action, entity_type, entity_id, target_username, result, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            id_user, username, action, entity_type,
            str(entity_id) if entity_id is not None else None,
            target_username, result, now(),
        ),
    )


def record_activity(
    conn: sqlite3.Connection,
    *,
    id_barang: int,
    nama_barang: str,
    satuan: str | None,
    jenis: str,
    jumlah: float | None = None,
    stok_sebelum: float | None = None,
    stok_sesudah: float | None = None,
    detail: str | None = None,
    id_riwayat: int | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO activity_logs (
            id_riwayat, id_barang, nama_barang, satuan, jenis, jumlah,
            stok_sebelum, stok_sesudah, detail, waktu_aktivitas
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            id_riwayat, id_barang, nama_barang, satuan, jenis, jumlah,
            stok_sebelum, stok_sesudah, detail, activity_now(),
        ),
    )
