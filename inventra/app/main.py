"""API INVENTRA (FastAPI) sesuai Desain API pada proposal."""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from . import service
from .database import audit, get_conn, init_db, now
from .schemas import BarangCreate, BarangUpdate, StokUpdate

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="INVENTRA",
    description="Intelligent Inventory & Stock Assistant for Daily Goods",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/", include_in_schema=False)
def beranda():
    return FileResponse(STATIC_DIR / "index.html")


def _barang_atau_404(conn: sqlite3.Connection, id_barang: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM barang WHERE id_barang = ?", (id_barang,)).fetchone()
    if row is None:
        # Situasi "Barang belum terdaftar"
        raise HTTPException(404, "Barang belum terdaftar. Tambahkan atau periksa data barang.")
    return row


# 1 & 2: /api/barang ---------------------------------------------------------
@app.get("/api/barang")
def daftar_barang():
    with get_conn() as conn:
        return service.ambil_persediaan(conn)


@app.post("/api/barang", status_code=201)
def tambah_barang(data: BarangCreate):
    with get_conn() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO barang (kode_barang, nama_barang, kategori, satuan) VALUES (?, ?, ?, ?)",
                (data.kode_barang, data.nama_barang, data.kategori, data.satuan),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Kode barang sudah digunakan.")
        id_barang = cur.lastrowid
        waktu = now()
        conn.execute(
            "INSERT INTO persediaan (id_barang, jumlah_stok, batas_minimum, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (id_barang, data.jumlah_stok, data.batas_minimum, waktu),
        )
        conn.execute(
            "INSERT INTO riwayat_stok (id_barang, stok_sebelum, stok_sesudah, waktu_perubahan)"
            " VALUES (?, NULL, ?, ?)",
            (id_barang, data.jumlah_stok, waktu),
        )
        audit(conn, f"Barang baru #{id_barang}: {data.nama_barang}")
        service.periksa_ulang(conn)  # BR-08
        return next(b for b in service.ambil_persediaan(conn) if b["id_barang"] == id_barang)


# 3: PUT /api/barang/{id} ----------------------------------------------------
@app.put("/api/barang/{id_barang}")
def ubah_barang(id_barang: int, data: BarangUpdate):
    with get_conn() as conn:
        _barang_atau_404(conn, id_barang)
        isi = data.model_dump(exclude_unset=True)
        if not isi:
            raise HTTPException(422, "Tidak ada data yang diubah.")
        kolom_barang = {k: v for k, v in isi.items() if k in ("nama_barang", "kode_barang", "kategori", "satuan")}
        if "nama_barang" in kolom_barang and not (kolom_barang["nama_barang"] or "").strip():
            raise HTTPException(422, "nama_barang tidak boleh kosong.")
        try:
            if kolom_barang:
                sets = ", ".join(f"{k} = ?" for k in kolom_barang)
                conn.execute(
                    f"UPDATE barang SET {sets} WHERE id_barang = ?",
                    (*kolom_barang.values(), id_barang),
                )
            if "batas_minimum" in isi and isi["batas_minimum"] is not None:
                conn.execute(
                    "UPDATE persediaan SET batas_minimum = ?, updated_at = ? WHERE id_barang = ?",
                    (isi["batas_minimum"], now(), id_barang),
                )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Kode barang sudah digunakan.")
        audit(conn, f"Data barang #{id_barang} diperbarui")
        service.periksa_ulang(conn)  # BR-08
        return next(b for b in service.ambil_persediaan(conn) if b["id_barang"] == id_barang)


# 4 & 5: /api/stok -----------------------------------------------------------
@app.put("/api/stok/{id_barang}")
def ubah_stok(id_barang: int, data: StokUpdate):
    with get_conn() as conn:
        _barang_atau_404(conn, id_barang)
        service.catat_stok(conn, id_barang, data.jumlah_stok)
        service.periksa_ulang(conn)  # BR-08
        return next(b for b in service.ambil_persediaan(conn) if b["id_barang"] == id_barang)


@app.get("/api/stok")
def info_stok():
    with get_conn() as conn:
        return service.ambil_persediaan(conn)


@app.get("/api/stok/{id_barang}/riwayat")
def riwayat_stok(id_barang: int):
    with get_conn() as conn:
        _barang_atau_404(conn, id_barang)
        rows = conn.execute(
            "SELECT stok_sebelum, stok_sesudah, waktu_perubahan FROM riwayat_stok"
            " WHERE id_barang = ? ORDER BY id_riwayat DESC",
            (id_barang,),
        ).fetchall()
        return [dict(r) for r in rows]


# 6: /api/pemeriksaan-stok ----------------------------------------------------
@app.get("/api/pemeriksaan-stok")
def pemeriksaan_stok():
    with get_conn() as conn:
        service.periksa_ulang(conn)
        rows = conn.execute(
            """
            SELECT h.id_barang, b.nama_barang, p.jumlah_stok, p.batas_minimum,
                   h.status_stok AS status, h.pesan, h.waktu_pemeriksaan
            FROM hasil_pemeriksaan h
            JOIN barang b ON b.id_barang = h.id_barang
            LEFT JOIN persediaan p ON p.id_barang = h.id_barang
            ORDER BY b.nama_barang
            """
        ).fetchall()
        return [dict(r) for r in rows]


# 7: /api/rekomendasi ---------------------------------------------------------
@app.get("/api/rekomendasi")
def rekomendasi():
    with get_conn() as conn:
        service.periksa_ulang(conn)
        rows = conn.execute(
            """
            SELECT r.id_rekomendasi, r.id_barang, b.nama_barang, b.satuan,
                   r.alasan_rekomendasi, r.jumlah_saran, r.status_rekomendasi, r.waktu_rekomendasi
            FROM rekomendasi_pengadaan r JOIN barang b ON b.id_barang = r.id_barang
            ORDER BY b.nama_barang
            """
        ).fetchall()
        return {
            "catatan": "Rekomendasi hanya bahan pertimbangan; keputusan pembelian ada pada pengguna.",
            "data": [dict(r) for r in rows],
        }
