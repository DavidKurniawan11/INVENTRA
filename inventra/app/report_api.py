"""Authenticated report previews and safe CSV/XLSX exports."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .agent import jalankan_agen
from .database import audit_event, get_conn, local_day_utc_range
from .schemas import JenisAktivitas
from .security import require_roles
from .service import ambil_persediaan

router = APIRouter(tags=["reports"])
REPORT_TITLES = {
    "activities": "Riwayat Aktivitas",
    "sales": "Transaksi Stok Keluar",
    "restocks": "Transaksi Stok Masuk",
    "inventory": "Persediaan Barang",
    "low_stock": "Stok Rendah",
    "recommendations": "Rekomendasi Pengadaan",
    "operational_summary": "Ringkasan Aktivitas Operasional",
}
ALLOWED_REPORTS = set(REPORT_TITLES)
FORMULA_PREFIXES = ("=", "+", "-", "@")
INVALID_FILENAME = re.compile(r"[^A-Za-z0-9_-]+")


@dataclass
class ReportResult:
    columns: list[tuple[str, str]]
    rows: list[dict[str, Any]]
    summary: dict[str, Any]
    note: str | None = None


def _validate_filters(
    start_date: date | None,
    end_date: date | None,
    jenis: JenisAktivitas | None,
) -> None:
    if (start_date is None) != (end_date is None):
        raise HTTPException(422, "Tanggal mulai dan tanggal akhir harus diisi bersamaan.")
    if start_date and end_date and end_date < start_date:
        raise HTTPException(422, "Tanggal akhir harus sama dengan atau setelah tanggal mulai.")
    if jenis and jenis.value not in {
        "barang_ditambahkan", "penjualan", "restok", "penyesuaian_stok", "batas_minimum_diubah"
    }:
        raise HTTPException(422, "Jenis aktivitas tidak valid.")


def _activity_filters(
    start_date: date | None,
    end_date: date | None,
    jenis: JenisAktivitas | None,
    nama_barang: str | None,
    report_type: str,
) -> tuple[str, list[Any]]:
    conditions: list[str] = []
    values: list[Any] = []
    if start_date and end_date:
        start, _ = local_day_utc_range(start_date)
        _, end = local_day_utc_range(end_date)
        conditions.extend(("waktu_aktivitas >= ?", "waktu_aktivitas < ?"))
        values.extend((start, end))
    if report_type == "sales":
        conditions.append("jenis = 'penjualan'")
    elif report_type == "restocks":
        conditions.append("jenis = 'restok'")
    elif jenis:
        conditions.append("jenis = ?")
        values.append(jenis.value)
    if nama_barang and nama_barang.strip():
        conditions.append("nama_barang LIKE ?")
        values.append(f"%{nama_barang.strip()}%")
    return ("WHERE " + " AND ".join(conditions) if conditions else ""), values


def _read_report(
    conn,
    report_type: str,
    start_date: date | None,
    end_date: date | None,
    jenis: JenisAktivitas | None,
    nama_barang: str | None,
) -> ReportResult:
    if report_type in {"activities", "sales", "restocks"}:
        where, values = _activity_filters(start_date, end_date, jenis, nama_barang, report_type)
        rows = conn.execute(
            f"""
            SELECT id_aktivitas, nama_barang, satuan, jenis, jumlah, stok_sebelum,
                   stok_sesudah, detail, waktu_aktivitas
            FROM activity_logs {where}
            ORDER BY waktu_aktivitas DESC, id_aktivitas DESC
            """,
            values,
        ).fetchall()
        data = [dict(row) for row in rows]
        units = sum(float(row["jumlah"] or 0) for row in data)
        return ReportResult(
            [
                ("Waktu", "waktu_aktivitas"), ("Barang", "nama_barang"),
                ("Jenis", "jenis"), ("Jumlah", "jumlah"), ("Satuan", "satuan"),
                ("Stok Sebelum", "stok_sebelum"), ("Stok Sesudah", "stok_sesudah"),
                ("Detail", "detail"),
            ],
            data,
            {"jumlah_catatan": len(data), "jumlah_unit_tercatat": units},
        )

    if report_type in {"inventory", "low_stock"}:
        conditions = ["p.id_barang IS NOT NULL"]
        values: list[Any] = []
        if report_type == "low_stock":
            conditions.append("p.jumlah_stok <= p.batas_minimum")
        if nama_barang and nama_barang.strip():
            conditions.append("(b.nama_barang LIKE ? OR COALESCE(b.kode_barang, '') LIKE ?)")
            pattern = f"%{nama_barang.strip()}%"
            values.extend((pattern, pattern))
        rows = conn.execute(
            f"""
            SELECT b.id_barang, b.kode_barang, b.nama_barang, b.kategori, b.satuan,
                   p.jumlah_stok, p.batas_minimum, p.updated_at
            FROM barang b JOIN persediaan p ON p.id_barang = b.id_barang
            WHERE {' AND '.join(conditions)}
            ORDER BY b.nama_barang COLLATE NOCASE
            """,
            values,
        ).fetchall()
        data = [dict(row) for row in rows]
        return ReportResult(
            [
                ("Kode", "kode_barang"), ("Nama Barang", "nama_barang"),
                ("Kategori", "kategori"), ("Stok", "jumlah_stok"),
                ("Satuan", "satuan"), ("Batas Minimum", "batas_minimum"),
                ("Diperbarui", "updated_at"),
            ],
            data,
            {"jumlah_barang": len(data)},
            "Laporan persediaan adalah snapshot saat ini; tanggal transaksi tidak berlaku.",
        )

    if report_type == "recommendations":
        goods = ambil_persediaan(conn)
        checks, recommendations = jalankan_agen(goods)
        by_id = {item["id_barang"]: item for item in goods}
        data = []
        for recommendation in recommendations:
            item = by_id.get(recommendation.id_barang)
            if item is None:
                continue
            if nama_barang and nama_barang.strip() and nama_barang.casefold() not in item["nama_barang"].casefold():
                continue
            data.append({
                "nama_barang": item["nama_barang"],
                "stok_saat_ini": item["jumlah_stok"],
                "batas_minimum": item["batas_minimum"],
                "jumlah_saran": recommendation.jumlah_saran,
                "status": "menunggu",
                "alasan": recommendation.alasan,
                "satuan": item["satuan"] or "unit",
            })
        return ReportResult(
            [
                ("Nama Barang", "nama_barang"), ("Stok Saat Ini", "stok_saat_ini"),
                ("Batas Minimum", "batas_minimum"), ("Jumlah Saran", "jumlah_saran"),
                ("Satuan", "satuan"), ("Status", "status"), ("Alasan", "alasan"),
            ],
            data,
            {"jumlah_rekomendasi": len(data)},
            "Rekomendasi dihitung dari aturan agent dan kondisi stok saat ini; bukan data historis.",
        )

    if report_type == "operational_summary":
        where, values = _activity_filters(start_date, end_date, jenis, nama_barang, "activities")
        row = conn.execute(
            f"""
            SELECT COUNT(*) AS jumlah_aktivitas,
                   COALESCE(SUM(CASE WHEN jenis = 'penjualan' THEN jumlah ELSE 0 END), 0) AS unit_terjual,
                   COALESCE(SUM(CASE WHEN jenis = 'restok' THEN jumlah ELSE 0 END), 0) AS unit_restok
            FROM activity_logs {where}
            """,
            values,
        ).fetchone()
        data = [dict(row)]
        return ReportResult(
            [
                ("Total Aktivitas", "jumlah_aktivitas"),
                ("Unit Terjual", "unit_terjual"),
                ("Unit Restok", "unit_restok"),
            ],
            data,
            {"jumlah_aktivitas": row["jumlah_aktivitas"], "unit_terjual": row["unit_terjual"], "unit_restok": row["unit_restok"]},
        )

    raise HTTPException(404, "Jenis laporan tidak tersedia.")


def _period_label(start_date: date | None, end_date: date | None) -> str:
    if start_date and end_date:
        return f"{start_date.isoformat()} sampai {end_date.isoformat()}"
    return "Seluruh periode yang tersedia"


def _spreadsheet_safe(value: Any) -> Any:
    if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def _excel_value(key: str, value: Any) -> Any:
    if value is None:
        return ""
    if key in {"waktu_aktivitas", "updated_at"} and isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.astimezone().replace(tzinfo=None)
        except ValueError:
            return _spreadsheet_safe(value)
    return _spreadsheet_safe(value)


def _filename(report_type: str, file_format: str, start_date: date | None, end_date: date | None) -> str:
    title = INVALID_FILENAME.sub("_", REPORT_TITLES[report_type].replace(" ", "_")).strip("_")
    period = f"{start_date.isoformat()}_{end_date.isoformat()}" if start_date and end_date else date.today().isoformat()
    return f"INVENTRA_Laporan_{title}_{period}.{file_format}"


def _csv_bytes(result: ReportResult) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow([label for label, _ in result.columns])
    for row in result.rows:
        writer.writerow([_spreadsheet_safe(row.get(key)) for _, key in result.columns])
    return ("\ufeff" + stream.getvalue()).encode("utf-8")


def _xlsx_bytes(
    result: ReportResult,
    report_type: str,
    start_date: date | None,
    end_date: date | None,
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Laporan"
    max_column = max(1, len(result.columns))
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_column)
    title_cell = sheet.cell(1, 1, "INVENTRA — " + REPORT_TITLES[report_type])
    title_cell.font = Font(name="Aptos Display", size=16, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill("solid", fgColor="315E3B")
    title_cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 30
    sheet.cell(2, 1, "Periode")
    sheet.cell(2, 2, _period_label(start_date, end_date))
    sheet.cell(3, 1, "Dibuat")
    sheet.cell(3, 2, datetime.now().astimezone().replace(tzinfo=None))
    sheet.cell(3, 2).number_format = "dd mmm yyyy hh:mm"
    header_row = 5
    for column, (label, _) in enumerate(result.columns, 1):
        cell = sheet.cell(header_row, column, label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="315E3B")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row_number, row in enumerate(result.rows, header_row + 1):
        for column, (_, key) in enumerate(result.columns, 1):
            cell = sheet.cell(row_number, column, _excel_value(key, row.get(key)))
            if key in {"waktu_aktivitas", "updated_at"} and isinstance(cell.value, datetime):
                cell.number_format = "dd mmm yyyy hh:mm"
            if row_number % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F2F6F0")
    for column, (_, key) in enumerate(result.columns, 1):
        values = [str(sheet.cell(row, column).value or "") for row in range(header_row, sheet.max_row + 1)]
        width = min(max(max((len(value) for value in values), default=10) + 2, 12), 48)
        sheet.column_dimensions[get_column_letter(column)].width = width
        if key in {"alasan", "detail"}:
            for row_number in range(header_row + 1, sheet.max_row + 1):
                sheet.cell(row_number, column).alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A6"
    sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(max_column)}{max(sheet.max_row, header_row)}"
    summary_row = sheet.max_row + 2
    sheet.cell(summary_row, 1, "Ringkasan")
    sheet.cell(summary_row, 1).font = Font(bold=True, color="315E3B")
    for offset, (key, value) in enumerate(result.summary.items(), summary_row + 1):
        sheet.cell(offset, 1, key.replace("_", " ").title())
        sheet.cell(offset, 2, value)
    if result.note:
        sheet.cell(summary_row + len(result.summary) + 2, 1, result.note)
        sheet.cell(summary_row + len(result.summary) + 2, 1).alignment = Alignment(wrap_text=True)
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def _parse_report_type(report_type: str) -> str:
    if report_type not in ALLOWED_REPORTS:
        raise HTTPException(404, "Jenis laporan tidak tersedia.")
    return report_type


@router.get("/api/reports/preview")
def preview_report(
    request: Request,
    report_type: str = Query(...),
    start_date: date | None = None,
    end_date: date | None = None,
    jenis: JenisAktivitas | None = None,
    nama_barang: str | None = Query(default=None, max_length=120),
):
    require_roles(request, "ADMIN", "OPERATOR")
    report_type = _parse_report_type(report_type)
    _validate_filters(start_date, end_date, jenis)
    with get_conn() as conn:
        result = _read_report(conn, report_type, start_date, end_date, jenis, nama_barang)
    return {
        "report_type": report_type,
        "title": REPORT_TITLES[report_type],
        "period": _period_label(start_date, end_date),
        "row_count": len(result.rows),
        "summary": result.summary,
        "note": result.note,
        "columns": [label for label, _ in result.columns],
        "fields": [key for _, key in result.columns],
        "preview": result.rows[:20],
    }


@router.get("/api/reports/{report_type}.{file_format}")
def export_report(
    report_type: str,
    file_format: str,
    request: Request,
    start_date: date | None = None,
    end_date: date | None = None,
    jenis: JenisAktivitas | None = None,
    nama_barang: str | None = Query(default=None, max_length=120),
):
    user = require_roles(request, "ADMIN", "OPERATOR")
    report_type = _parse_report_type(report_type)
    if file_format not in {"csv", "xlsx"}:
        raise HTTPException(404, "Format ekspor tidak tersedia.")
    _validate_filters(start_date, end_date, jenis)
    with get_conn() as conn:
        result = _read_report(conn, report_type, start_date, end_date, jenis, nama_barang)
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="report_export", entity_type=report_type, result="success",
        )
    if file_format == "csv":
        body = _csv_bytes(result)
        media_type = "text/csv; charset=utf-8"
    else:
        body = _xlsx_bytes(result, report_type, start_date, end_date)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{_filename(report_type, file_format, start_date, end_date)}"'},
    )
