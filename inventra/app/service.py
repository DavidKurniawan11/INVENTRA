"""Layanan yang menghubungkan database dengan agen cerdas (BR-02, BR-08)."""
from __future__ import annotations

import sqlite3

from .agent import jalankan_agen
from .database import audit, now


def ambil_persediaan(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT b.id_barang, b.kode_barang, b.nama_barang, b.kategori, b.satuan,
               p.jumlah_stok, p.batas_minimum, p.updated_at
        FROM barang b LEFT JOIN persediaan p ON p.id_barang = b.id_barang
        ORDER BY b.nama_barang
        """
    ).fetchall()
    return [dict(r) for r in rows]


def periksa_ulang(conn: sqlite3.Connection) -> None:
    """Jalankan agen atas data terbaru lalu simpan hasilnya.

    Rekomendasi berstatus 'menunggu' diganti sesuai kondisi stok terbaru.
    """
    data = ambil_persediaan(conn)
    hasil_list, rekom_list = jalankan_agen(data)
    waktu = now()

    conn.execute("DELETE FROM hasil_pemeriksaan")
    for h in hasil_list:
        if h.id_barang is None:
            continue
        conn.execute(
            "INSERT INTO hasil_pemeriksaan (id_barang, status_stok, pesan, waktu_pemeriksaan)"
            " VALUES (?, ?, ?, ?)",
            (h.id_barang, h.status, h.pesan, waktu),
        )

    conn.execute("DELETE FROM rekomendasi_pengadaan WHERE status_rekomendasi = 'menunggu'")
    for r in rekom_list:
        conn.execute(
            "INSERT INTO rekomendasi_pengadaan"
            " (id_barang, alasan_rekomendasi, jumlah_saran, status_rekomendasi, waktu_rekomendasi)"
            " VALUES (?, ?, ?, 'menunggu', ?)",
            (r.id_barang, r.alasan, r.jumlah_saran, waktu),
        )
    audit(conn, f"Pemeriksaan stok: {len(hasil_list)} barang, {len(rekom_list)} rekomendasi")


def catat_stok(conn: sqlite3.Connection, id_barang: int, stok_baru: float) -> None:
    """Simpan stok baru + riwayat (NFR-08, integritas data)."""
    lama = conn.execute(
        "SELECT jumlah_stok FROM persediaan WHERE id_barang = ?", (id_barang,)
    ).fetchone()
    waktu = now()
    if lama is None:
        raise LookupError("persediaan belum ada")
    conn.execute(
        "UPDATE persediaan SET jumlah_stok = ?, updated_at = ? WHERE id_barang = ?",
        (stok_baru, waktu, id_barang),
    )
    conn.execute(
        "INSERT INTO riwayat_stok (id_barang, stok_sebelum, stok_sesudah, waktu_perubahan)"
        " VALUES (?, ?, ?, ?)",
        (id_barang, lama["jumlah_stok"], stok_baru, waktu),
    )
    audit(conn, f"Stok barang #{id_barang}: {lama['jumlah_stok']:g} -> {stok_baru:g}")
