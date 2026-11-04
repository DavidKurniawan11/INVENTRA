"""Isi data contoh warung agar demo langsung terlihat.

Pakai:  python seed.py
"""
from app.database import get_conn, init_db
from app import service
from app.database import now, audit

CONTOH = [
    ("Beras", "kg", 8, 10),
    ("Minyak Goreng", "liter", 15, 5),
    ("Gula Pasir", "kg", 3, 4),
    ("Telur", "kg", 12, 6),
    ("Mie Instan", "pcs", 40, 30),
    ("Kopi Sachet", "pcs", 20, 25),
    ("Sabun Mandi", "pcs", 9, 5),
]


def main() -> None:
    init_db()
    with get_conn() as conn:
        if conn.execute("SELECT COUNT(*) FROM barang").fetchone()[0]:
            print("Database sudah berisi data; seed dilewati.")
            return
        for nama, satuan, stok, minimum in CONTOH:
            cur = conn.execute(
                "INSERT INTO barang (nama_barang, satuan, kategori) VALUES (?, ?, 'Kebutuhan harian')",
                (nama, satuan),
            )
            waktu = now()
            conn.execute(
                "INSERT INTO persediaan (id_barang, jumlah_stok, batas_minimum, updated_at) VALUES (?, ?, ?, ?)",
                (cur.lastrowid, stok, minimum, waktu),
            )
            conn.execute(
                "INSERT INTO riwayat_stok (id_barang, stok_sebelum, stok_sesudah, waktu_perubahan)"
                " VALUES (?, NULL, ?, ?)",
                (cur.lastrowid, stok, waktu),
            )
        audit(conn, "Seed data contoh")
        service.periksa_ulang(conn)
    print(f"{len(CONTOH)} barang contoh ditambahkan.")


if __name__ == "__main__":
    main()
