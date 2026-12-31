"""Grounded Indonesian inventory answers; deterministic and database-backed."""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime

from .agent import jalankan_agen
from .database import local_day_utc_range
from .service import ambil_persediaan

SENSITIVE_VALUE = re.compile(
    r"(?i)\b(password|passphrase|kata sandi|api[\s_-]?key|token)\b"
    r"(\s*[:=]\s*|\s+)[^\s,;]+"
)
BEARER_VALUE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def sanitize_question(question: str) -> str:
    text = BEARER_VALUE.sub("Bearer [redacted]", question.strip())
    return SENSITIVE_VALUE.sub(r"\1 [redacted]", text)[:1000]


def _inventory_counts(conn: sqlite3.Connection) -> tuple[list[dict], list, list]:
    goods = ambil_persediaan(conn)
    checks, recommendations = jalankan_agen(goods)
    return goods, checks, recommendations


def _summary_today(conn: sqlite3.Connection) -> dict:
    today = datetime.now().astimezone().date()
    start, end = local_day_utc_range(today)
    reset = conn.execute(
        "SELECT waktu_reset FROM activity_daily_resets WHERE tanggal_lokal = ?",
        (today.isoformat(),),
    ).fetchone()
    cutoff = reset["waktu_reset"] if reset else start
    counts = conn.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN jenis = 'penjualan' THEN jumlah ELSE 0 END), 0) AS sold,
            COALESCE(SUM(CASE WHEN jenis = 'restok' THEN jumlah ELSE 0 END), 0) AS restocked,
            COUNT(*) AS activities
        FROM activity_logs
        WHERE waktu_aktivitas >= ? AND waktu_aktivitas < ?
        """,
        (cutoff, end),
    ).fetchone()
    return {
        "date": today.isoformat(),
        "sold": counts["sold"],
        "restocked": counts["restocked"],
        "activities": counts["activities"],
    }


def _answer_period(conn: sqlite3.Connection, question: str) -> str:
    dates = ISO_DATE.findall(question)
    if len(dates) < 2:
        return "Untuk merangkum riwayat, sertakan tanggal mulai dan akhir dalam format YYYY-MM-DD."
    try:
        start_day = date.fromisoformat(dates[0])
        end_day = date.fromisoformat(dates[1])
    except ValueError:
        return "Format tanggal tidak valid. Gunakan YYYY-MM-DD untuk tanggal mulai dan akhir."
    if end_day < start_day:
        return "Tanggal akhir harus sama dengan atau setelah tanggal mulai."
    start, _ = local_day_utc_range(start_day)
    _, end = local_day_utc_range(end_day)
    rows = conn.execute(
        """
        SELECT jenis, COUNT(*) AS transactions,
               COALESCE(SUM(jumlah), 0) AS units
        FROM activity_logs
        WHERE waktu_aktivitas >= ? AND waktu_aktivitas < ?
          AND jenis IN ('penjualan', 'restok')
        GROUP BY jenis
        """,
        (start, end),
    ).fetchall()
    totals = {row["jenis"]: row for row in rows}
    sales = totals.get("penjualan")
    restocks = totals.get("restok")
    if not sales and not restocks:
        return f"Tidak ada transaksi stok yang tercatat pada {start_day.isoformat()} sampai {end_day.isoformat()}."
    return (
        f"Ringkasan transaksi {start_day.isoformat()}–{end_day.isoformat()}: "
        f"penjualan {sales['transactions'] if sales else 0} transaksi / {sales['units'] if sales else 0:g} unit; "
        f"restok {restocks['transactions'] if restocks else 0} transaksi / {restocks['units'] if restocks else 0:g} unit."
    )


def jawab_pertanyaan(conn: sqlite3.Connection, question: str) -> str:
    """Answer only from current inventory, existing agent rules, and activity rows."""
    q = question.casefold()
    if any(word in q for word in ("riwayat", "periode", "rentang tanggal", "transaksi")):
        if ISO_DATE.findall(question) or any(word in q for word in ("periode", "riwayat", "rentang tanggal")):
            return _answer_period(conn, question)

    goods, checks, recommendations = _inventory_counts(conn)
    low = [check for check in checks if check.status == "Stok Rendah"]
    today = _summary_today(conn)

    if "terjual" in q or "penjualan" in q or "unit keluar" in q:
        return f"Hari ini ({today['date']}) tercatat {today['sold']:g} unit terjual."
    if "aktivitas" in q or "operasional" in q:
        return (
            f"Ringkasan hari ini ({today['date']}): {today['activities']} aktivitas, "
            f"{today['sold']:g} unit terjual, dan {today['restocked']:g} unit restok masuk."
        )
    if "pimpinan" in q or "laporan singkat" in q or "ringkasan" in q:
        return (
            f"Ringkasan INVENTRA hari ini ({today['date']}): {len(goods)} barang terdaftar, "
            f"{len(low)} barang berstatus stok rendah, {len(recommendations)} rekomendasi pengadaan, "
            f"{today['sold']:g} unit terjual, dan {today['restocked']:g} unit direstok."
        )
    if "total" in q and any(word in q for word in ("barang", "produk", "item")):
        return f"Total barang terdaftar saat ini: {len(goods)}."
    if any(word in q for word in ("rekomendasi", "restok", "pengadaan", "beli kembali")):
        if not recommendations:
            return "Saat ini tidak ada barang yang memenuhi aturan rekomendasi pengadaan."
        details = []
        by_id = {item["id_barang"]: item for item in goods}
        for recommendation in recommendations:
            item = by_id.get(recommendation.id_barang)
            unit = (item or {}).get("satuan") or "unit"
            stock = (item or {}).get("jumlah_stok")
            minimum = (item or {}).get("batas_minimum")
            details.append(
                f"{recommendation.nama_barang}: stok {stock:g} {unit}, batas minimum {minimum:g} {unit}, "
                f"saran {recommendation.jumlah_saran:g} {unit}."
            )
        return "Rekomendasi berdasarkan aturan stok saat ini: " + " ".join(details)
    if any(word in q for word in ("terendah", "paling rendah", "stok minimum", "stok paling sedikit")):
        if not goods:
            return "Data barang belum tersedia."
        ordered = sorted(goods, key=lambda item: (item["jumlah_stok"], item["nama_barang"].casefold()))
        minimum_stock = ordered[0]["jumlah_stok"]
        lowest = [item for item in ordered if item["jumlah_stok"] == minimum_stock]
        return "Stok terendah saat ini: " + ", ".join(
            f"{item['nama_barang']} ({item['jumlah_stok']:g} {item['satuan'] or 'unit'})"
            for item in lowest
        ) + "."
    if any(word in q for word in ("stok", "persediaan", "barang", "perhatikan")):
        if not goods:
            return "Data persediaan belum tersedia."
        if not low:
            return f"Kondisi persediaan: {len(goods)} barang terdaftar dan tidak ada yang berada pada atau di bawah batas minimum."
        names = ", ".join(item.nama_barang for item in low)
        return f"Kondisi persediaan: {len(goods)} barang terdaftar; {len(low)} berstatus stok rendah: {names}."
    return (
        "Saya dapat membantu memeriksa total barang, stok terendah, rekomendasi pengadaan, "
        "penjualan hari ini, aktivitas, atau riwayat transaksi. Untuk riwayat, sertakan dua tanggal YYYY-MM-DD."
    )
