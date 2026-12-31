from datetime import datetime


def test_stock_movement_analytics_uses_transactions_and_daily_stock_history(client):
    item = client.post(
        "/api/barang",
        json={
            "nama_barang": "Minyak",
            "jumlah_stok": 8,
            "batas_minimum": 3,
            "satuan": "liter",
        },
    )
    assert item.status_code == 201
    item_id = item.json()["id_barang"]
    assert client.post(
        f"/api/stok/{item_id}/transaksi",
        json={"jenis": "penjualan", "jumlah": 2},
    ).status_code == 200
    assert client.post(
        f"/api/stok/{item_id}/transaksi",
        json={"jenis": "restok", "jumlah": 1},
    ).status_code == 200

    response = client.get("/api/analitik/pergerakan", params={"days": 7})
    assert response.status_code == 200
    result = response.json()
    assert len(result["data"]) == 7
    today = datetime.now().astimezone().date().isoformat()
    current_day = next(day for day in result["data"] if day["tanggal"] == today)
    assert current_day["unit_terjual"] == 2
    assert current_day["unit_restok"] == 1
    assert current_day["transaksi"] == 2
    assert current_day["total_stok"] == 7
    assert current_day["barang_terlacak"] == 1
    assert result["has_transactions"] is True
    assert result["has_inventory_history"] is True


def test_stock_movement_analytics_reports_empty_history_without_simulated_values(client):
    response = client.get("/api/analitik/pergerakan", params={"days": 7})
    assert response.status_code == 200
    result = response.json()
    assert result["has_transactions"] is False
    assert result["has_inventory_history"] is False
    assert all(day["total_stok"] is None for day in result["data"])
