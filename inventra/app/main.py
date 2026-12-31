"""API INVENTRA (FastAPI) sesuai Desain API pada proposal."""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import service
from .database import (
    activity_now,
    audit,
    audit_event,
    get_conn,
    init_db,
    local_day_utc_range,
    now,
    record_activity,
)
from .schemas import BarangCreate, BarangUpdate, JenisAktivitas, StokUpdate, TransaksiStok
from .security import SESSION_COOKIE, authenticate_token, csrf_is_valid, require_roles
from .assistant_api import router as assistant_router
from .auth_api import router as auth_router
from .report_api import router as report_router
from .user_api import router as user_router

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="INVENTRA",
    description="Intelligent Inventory & Stock Assistant for Daily Goods",
    version="2.0.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

PUBLIC_API_PATHS = {
    "/api/auth/login",
    "/api/auth/login-status",
    "/api/auth/bootstrap-status",
}
PASSWORD_CHANGE_PATHS = {
    "/api/auth/me",
    "/api/auth/logout",
    "/api/auth/change-password",
}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def protect_api(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API_PATHS:
        user = authenticate_token(request.cookies.get(SESSION_COOKIE))
        if user is None:
            return JSONResponse({"detail": "Autentikasi diperlukan."}, status_code=401)
        request.state.user = user
        if request.method in UNSAFE_METHODS and not csrf_is_valid(
            user["csrf_token"], request.headers.get("x-csrf-token")
        ):
            return JSONResponse({"detail": "Token CSRF tidak valid."}, status_code=403)
        if user["must_change_password"] and path not in PASSWORD_CHANGE_PATHS:
            return JSONResponse(
                {"detail": "Ganti password sebelum melanjutkan."},
                status_code=403,
            )
    return await call_next(request)


@app.get("/", include_in_schema=False)
def beranda(request: Request):
    if authenticate_token(request.cookies.get(SESSION_COOKIE)) is None:
        return RedirectResponse("/login", status_code=302)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/login", include_in_schema=False)
def halaman_login():
    return FileResponse(STATIC_DIR / "index.html")


app.include_router(auth_router)
app.include_router(user_router)
app.include_router(assistant_router)
app.include_router(report_router)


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
def tambah_barang(data: BarangCreate, request: Request):
    user = require_roles(request, "ADMIN", "OPERATOR")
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
        riwayat = conn.execute(
            "INSERT INTO riwayat_stok (id_barang, stok_sebelum, stok_sesudah, waktu_perubahan)"
            " VALUES (?, NULL, ?, ?)",
            (id_barang, data.jumlah_stok, waktu),
        )
        record_activity(
            conn,
            id_barang=id_barang,
            nama_barang=data.nama_barang,
            satuan=data.satuan,
            jenis="barang_ditambahkan",
            jumlah=data.jumlah_stok,
            stok_sesudah=data.jumlah_stok,
            detail=f"Barang ditambahkan dengan stok awal {data.jumlah_stok:g}",
            id_riwayat=riwayat.lastrowid,
        )
        audit(conn, f"Barang baru #{id_barang}: {data.nama_barang}")
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="item_create", entity_type="barang", entity_id=id_barang,
        )
        service.periksa_ulang(conn)  # BR-08
        return next(b for b in service.ambil_persediaan(conn) if b["id_barang"] == id_barang)


# 3: PUT /api/barang/{id} ----------------------------------------------------
@app.put("/api/barang/{id_barang}")
def ubah_barang(id_barang: int, data: BarangUpdate, request: Request):
    user = require_roles(request, "ADMIN", "OPERATOR")
    with get_conn() as conn:
        barang_lama = _barang_atau_404(conn, id_barang)
        isi = data.model_dump(exclude_unset=True)
        if not isi:
            raise HTTPException(422, "Tidak ada data yang diubah.")
        minimum_lama = conn.execute(
            "SELECT batas_minimum FROM persediaan WHERE id_barang = ?", (id_barang,)
        ).fetchone()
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
        minimum_baru = isi.get("batas_minimum")
        if (
            minimum_baru is not None
            and minimum_lama is not None
            and minimum_lama["batas_minimum"] != minimum_baru
        ):
            nama = kolom_barang.get("nama_barang", barang_lama["nama_barang"])
            satuan = kolom_barang.get("satuan", barang_lama["satuan"])
            record_activity(
                conn,
                id_barang=id_barang,
                nama_barang=nama,
                satuan=satuan,
                jenis="batas_minimum_diubah",
                detail=(
                    f"Batas minimum: {minimum_lama['batas_minimum']:g} -> "
                    f"{minimum_baru:g} {satuan or 'unit'}"
                ),
            )
        audit(conn, f"Data barang #{id_barang} diperbarui")
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="item_update", entity_type="barang", entity_id=id_barang,
        )
        service.periksa_ulang(conn)  # BR-08
        return next(b for b in service.ambil_persediaan(conn) if b["id_barang"] == id_barang)


@app.delete("/api/barang/{id_barang}", status_code=204)
def hapus_barang(id_barang: int, request: Request):
    user = require_roles(request, "ADMIN")
    with get_conn() as conn:
        barang = _barang_atau_404(conn, id_barang)
        audit(conn, f"Barang #{id_barang} dihapus: {barang['nama_barang']}")
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="item_delete", entity_type="barang", entity_id=id_barang,
        )
        conn.execute("DELETE FROM barang WHERE id_barang = ?", (id_barang,))
        service.periksa_ulang(conn)
    return Response(status_code=204)


# 4 & 5: /api/stok -----------------------------------------------------------
@app.put("/api/stok/{id_barang}")
def ubah_stok(id_barang: int, data: StokUpdate, request: Request):
    user = require_roles(request, "ADMIN", "OPERATOR")
    with get_conn() as conn:
        _barang_atau_404(conn, id_barang)
        service.catat_stok(conn, id_barang, data.jumlah_stok)
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="stock_adjustment", entity_type="barang", entity_id=id_barang,
        )
        service.periksa_ulang(conn)  # BR-08
        return next(b for b in service.ambil_persediaan(conn) if b["id_barang"] == id_barang)


@app.post("/api/stok/{id_barang}/transaksi")
def transaksi_stok(id_barang: int, data: TransaksiStok, request: Request):
    user = require_roles(request, "ADMIN", "OPERATOR")
    with get_conn() as conn:
        try:
            service.catat_transaksi_stok(conn, id_barang, data.jenis.value, data.jumlah)
        except LookupError:
            raise HTTPException(404, "Barang belum terdaftar atau persediaan belum tersedia.")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action=f"stock_{data.jenis.value}", entity_type="barang", entity_id=id_barang,
        )
        service.periksa_ulang(conn)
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


@app.get("/api/ringkasan-operasional")
def ringkasan_operasional():
    today = datetime.now().astimezone().date()
    start, end = local_day_utc_range(today)
    with get_conn() as conn:
        reset = conn.execute(
            "SELECT waktu_reset FROM activity_daily_resets WHERE tanggal_lokal = ?",
            (today.isoformat(),),
        ).fetchone()
        cutoff = reset["waktu_reset"] if reset else start
        counts = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN jenis = 'penjualan' THEN jumlah ELSE 0 END), 0)
                    AS unit_terjual,
                COALESCE(SUM(CASE WHEN jenis = 'restok' THEN jumlah ELSE 0 END), 0)
                    AS unit_restok,
                COUNT(*) AS total_aktivitas
            FROM activity_logs
            WHERE waktu_aktivitas >= ? AND waktu_aktivitas < ?
            """,
            (cutoff, end),
        ).fetchone()
        return {
            "tanggal": today.isoformat(),
            "unit_terjual_hari_ini": counts["unit_terjual"],
            "unit_restok_hari_ini": counts["unit_restok"],
            "total_aktivitas_hari_ini": counts["total_aktivitas"],
            "waktu_reset": reset["waktu_reset"] if reset else None,
        }


@app.get("/api/analitik/pergerakan")
def analitik_pergerakan(days: int = Query(default=7, ge=1, le=30)):
    today = datetime.now().astimezone().date()
    dates = [today - timedelta(days=offset) for offset in range(days - 1, -1, -1)]
    start, _ = local_day_utc_range(dates[0])
    _, end = local_day_utc_range(today + timedelta(days=1))
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT jenis, jumlah, waktu_aktivitas
            FROM activity_logs
            WHERE waktu_aktivitas >= ? AND waktu_aktivitas < ?
              AND jenis IN ('penjualan', 'restok')
            ORDER BY waktu_aktivitas, id_aktivitas
            """,
            (start, end),
        ).fetchall()
        daily = {
            day.isoformat(): {
                "tanggal": day.isoformat(),
                "unit_terjual": 0.0,
                "unit_restok": 0.0,
                "transaksi": 0,
                "total_stok": None,
                "barang_terlacak": 0,
            }
            for day in dates
        }
        for row in rows:
            day = datetime.fromisoformat(row["waktu_aktivitas"].replace("Z", "+00:00")).astimezone().date()
            entry = daily.get(day.isoformat())
            if entry is None:
                continue
            key = "unit_terjual" if row["jenis"] == "penjualan" else "unit_restok"
            entry[key] += float(row["jumlah"] or 0)
            entry["transaksi"] += 1

        for day in dates:
            _, cutoff = local_day_utc_range(day + timedelta(days=1))
            stock = conn.execute(
                """
                SELECT COUNT(stock_at_date) AS tracked_items,
                       COALESCE(SUM(stock_at_date), 0) AS total_stock
                FROM (
                    SELECT (
                        SELECT a.stok_sesudah
                        FROM activity_logs a
                        WHERE a.id_barang = p.id_barang
                          AND a.stok_sesudah IS NOT NULL
                          AND a.waktu_aktivitas < ?
                        ORDER BY a.waktu_aktivitas DESC, a.id_aktivitas DESC
                        LIMIT 1
                    ) AS stock_at_date
                    FROM persediaan p
                )
                """,
                (cutoff,),
            ).fetchone()
            daily[day.isoformat()]["total_stok"] = float(stock["total_stock"]) if stock["tracked_items"] else None
            daily[day.isoformat()]["barang_terlacak"] = stock["tracked_items"]

    return {
        "days": days,
        "data": list(daily.values()),
        "has_transactions": any(item["transaksi"] for item in daily.values()),
        "has_inventory_history": any(item["total_stok"] is not None for item in daily.values()),
    }


@app.get("/api/aktivitas")
def daftar_aktivitas(
    tanggal: date | None = None,
    jenis: JenisAktivitas | None = None,
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=200, ge=1, le=500),
):
    kondisi = []
    parameter: list[object] = []
    if tanggal is not None:
        start, end = local_day_utc_range(tanggal)
        kondisi.extend(("waktu_aktivitas >= ?", "waktu_aktivitas < ?"))
        parameter.extend((start, end))
    if jenis is not None:
        kondisi.append("jenis = ?")
        parameter.append(jenis.value)
    if q and q.strip():
        kondisi.append("(nama_barang LIKE ? OR COALESCE(detail, '') LIKE ?)")
        pattern = f"%{q.strip()}%"
        parameter.extend((pattern, pattern))
    where = f"WHERE {' AND '.join(kondisi)}" if kondisi else ""
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id_aktivitas, id_barang, nama_barang, satuan, jenis, jumlah,
                   stok_sebelum, stok_sesudah, detail, waktu_aktivitas
            FROM activity_logs
            {where}
            ORDER BY waktu_aktivitas DESC, id_aktivitas DESC
            LIMIT ?
            """,
            (*parameter, limit),
        ).fetchall()
        return [dict(row) for row in rows]


@app.post("/api/aktivitas/reset-hari-ini")
def reset_ringkasan_harian(request: Request):
    user = require_roles(request, "ADMIN")
    today = datetime.now().astimezone().date().isoformat()
    reset_at = activity_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO activity_daily_resets (tanggal_lokal, waktu_reset)
            VALUES (?, ?)
            ON CONFLICT(tanggal_lokal) DO UPDATE SET waktu_reset = excluded.waktu_reset
            """,
            (today, reset_at),
        )
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="daily_summary_reset", entity_type="activity_summary", result="success",
        )
    return {
        "tanggal": today,
        "waktu_reset": reset_at,
        "detail": "Ringkasan direset; riwayat aktivitas tetap tersimpan.",
    }


# 6: /api/pemeriksaan-stok ----------------------------------------------------
@app.get("/api/pemeriksaan-stok")
def pemeriksaan_stok():
    with get_conn() as conn:
        service.periksa_ulang(conn)
        rows = conn.execute(
            """
            SELECT h.id_barang, b.nama_barang, b.satuan, p.jumlah_stok, p.batas_minimum,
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
