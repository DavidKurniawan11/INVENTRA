"""Lapisan penyimpanan data (SQLite) sesuai Desain Data pada proposal."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone


def db_path() -> str:
    return os.environ.get("INVENTRA_DB", "inventra.db")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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
"""


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)


def audit(conn: sqlite3.Connection, aktivitas: str) -> None:
    conn.execute(
        "INSERT INTO audit_logs (aktivitas, waktu_aktivitas) VALUES (?, ?)",
        (aktivitas, now()),
    )
