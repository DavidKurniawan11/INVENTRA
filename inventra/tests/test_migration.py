import sqlite3


def test_legacy_database_upgrade_is_additive_and_keeps_inventory(tmp_path, monkeypatch):
    database = tmp_path / "legacy.db"
    monkeypatch.setenv("INVENTRA_DB", str(database))
    with sqlite3.connect(database) as conn:
        conn.executescript(
            """
            CREATE TABLE barang (
                id_barang INTEGER PRIMARY KEY AUTOINCREMENT,
                kode_barang TEXT UNIQUE,
                nama_barang TEXT NOT NULL,
                kategori TEXT,
                satuan TEXT
            );
            CREATE TABLE persediaan (
                id_persediaan INTEGER PRIMARY KEY AUTOINCREMENT,
                id_barang INTEGER NOT NULL UNIQUE REFERENCES barang(id_barang) ON DELETE CASCADE,
                jumlah_stok REAL NOT NULL,
                batas_minimum REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE riwayat_stok (
                id_riwayat INTEGER PRIMARY KEY AUTOINCREMENT,
                id_barang INTEGER NOT NULL REFERENCES barang(id_barang) ON DELETE CASCADE,
                stok_sebelum REAL,
                stok_sesudah REAL NOT NULL,
                waktu_perubahan TEXT NOT NULL
            );
            CREATE TABLE activity_logs (
                id_aktivitas INTEGER PRIMARY KEY AUTOINCREMENT,
                id_riwayat INTEGER UNIQUE REFERENCES riwayat_stok(id_riwayat) ON DELETE SET NULL,
                id_barang INTEGER REFERENCES barang(id_barang) ON DELETE SET NULL,
                nama_barang TEXT NOT NULL,
                satuan TEXT,
                jenis TEXT NOT NULL,
                jumlah REAL,
                stok_sebelum REAL,
                stok_sesudah REAL,
                detail TEXT,
                waktu_aktivitas TEXT NOT NULL
            );
            INSERT INTO barang (id_barang, kode_barang, nama_barang, kategori, satuan)
            VALUES (7, 'BR-7', 'Beras Legacy', 'Pokok', 'kg');
            INSERT INTO persediaan (id_barang, jumlah_stok, batas_minimum, updated_at)
            VALUES (7, 12, 4, '2026-01-01T00:00:00+00:00');
            INSERT INTO riwayat_stok (id_riwayat, id_barang, stok_sebelum, stok_sesudah, waktu_perubahan)
            VALUES (19, 7, 10, 12, '2026-01-01T00:00:00+00:00');
            INSERT INTO activity_logs (
                id_aktivitas, id_barang, nama_barang, satuan, jenis,
                jumlah, stok_sebelum, stok_sesudah, detail, waktu_aktivitas
            ) VALUES (
                31, 7, 'Beras Legacy', 'kg', 'restok',
                2, 10, 12, 'Legacy restock', '2026-01-01T00:00:00+00:00'
            );
            """
        )

    from app.database import init_db

    init_db()
    init_db()

    with sqlite3.connect(database) as conn:
        conn.row_factory = sqlite3.Row
        item = conn.execute(
            "SELECT id_barang, kode_barang, nama_barang, kategori, satuan FROM barang"
        ).fetchone()
        stock = conn.execute(
            "SELECT jumlah_stok, batas_minimum FROM persediaan WHERE id_barang = 7"
        ).fetchone()
        activities = conn.execute(
            "SELECT id_aktivitas, jenis, detail FROM activity_logs ORDER BY id_aktivitas"
        ).fetchall()
        tables = {
            row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        user_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(app_users)")
        }

    assert dict(item) == {
        "id_barang": 7,
        "kode_barang": "BR-7",
        "nama_barang": "Beras Legacy",
        "kategori": "Pokok",
        "satuan": "kg",
    }
    assert dict(stock) == {"jumlah_stok": 12.0, "batas_minimum": 4.0}
    assert any(row["id_aktivitas"] == 31 and row["detail"] == "Legacy restock" for row in activities)
    assert any(row["jenis"] == "penyesuaian_stok" for row in activities)
    assert {"app_users", "auth_sessions", "audit_events", "assistant_conversations"} <= tables
    assert integrity == "ok"
    assert version == 2
    assert {"login_attempts_reset_at", "deleted_at"} <= user_columns
