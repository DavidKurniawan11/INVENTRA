import csv
import io
from datetime import date

from openpyxl import load_workbook


def create_item(client, name):
    return client.post(
        "/api/barang",
        json={
            "nama_barang": name,
            "jumlah_stok": 8,
            "batas_minimum": 3,
            "satuan": "pcs",
        },
    )


def test_report_preview_and_filtered_csv_match_database_rows(client):
    item = create_item(client, "Beras")
    assert item.status_code == 201
    item_id = item.json()["id_barang"]
    sale = client.post(
        f"/api/stok/{item_id}/transaksi",
        json={"jenis": "penjualan", "jumlah": 2},
    )
    assert sale.status_code == 200

    params = {
        "report_type": "sales",
        "start_date": date.today().isoformat(),
        "end_date": date.today().isoformat(),
    }
    preview = client.get("/api/reports/preview", params=params)
    assert preview.status_code == 200
    assert preview.json()["row_count"] == 1
    assert preview.json()["summary"]["jumlah_unit_tercatat"] == 2
    assert preview.json()["fields"][1] == "nama_barang"
    assert preview.json()["preview"][0]["nama_barang"] == "Beras"

    export = client.get("/api/reports/sales.csv", params=params)
    assert export.status_code == 200
    assert "attachment;" in export.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8-sig"))))
    assert len(rows) == 2
    assert "Beras" in rows[1]


def test_spreadsheet_formula_injection_is_neutralized(client):
    from app.report_api import _spreadsheet_safe

    formula_name = "=1+1"
    assert _spreadsheet_safe("  =1+1") == "'  =1+1"
    item = create_item(client, formula_name)
    item_id = item.json()["id_barang"]
    client.post(
        f"/api/stok/{item_id}/transaksi",
        json={"jenis": "penjualan", "jumlah": 1},
    )
    params = {
        "start_date": date.today().isoformat(),
        "end_date": date.today().isoformat(),
    }

    csv_response = client.get("/api/reports/sales.csv", params=params)
    assert f"'{formula_name}" in csv_response.content.decode("utf-8-sig")

    xlsx_response = client.get("/api/reports/sales.xlsx", params=params)
    assert xlsx_response.status_code == 200
    sheet = load_workbook(io.BytesIO(xlsx_response.content), data_only=False).active
    assert sheet["B6"].value == f"'{formula_name}"
    assert sheet["B6"].data_type == "s"


def test_report_filters_validate_period_and_operator_access(client):
    assert client.get(
        "/api/reports/preview",
        params={"report_type": "activities", "start_date": "2026-03-10"},
    ).status_code == 422
    assert client.get(
        "/api/reports/preview",
        params={
            "report_type": "activities",
            "start_date": "2026-03-11",
            "end_date": "2026-03-10",
        },
    ).status_code == 422
    assert client.get(
        "/api/reports/preview",
        params={"report_type": "unknown"},
    ).status_code == 404


def test_report_endpoints_require_authentication(client):
    client.cookies.clear()
    assert client.get("/api/reports/preview", params={"report_type": "inventory"}).status_code == 401
    assert client.get("/api/reports/inventory.xlsx").status_code == 401
