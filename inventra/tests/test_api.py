"""Pengujian integrasi API (aplikasi web + database + agen)."""
import os
import sqlite3
from datetime import date


def tambah(client, nama="Beras", stok=20, minimum=10, **extra):
    return client.post("/api/barang", json={
        "nama_barang": nama, "jumlah_stok": stok, "batas_minimum": minimum, "satuan": "kg", **extra,
    })


def test_input_data_lengkap(client):
    r = tambah(client)
    assert r.status_code == 201
    assert r.json()["nama_barang"] == "Beras"
    assert client.get("/api/barang").json()[0]["jumlah_stok"] == 20
    assert client.get("/api/pemeriksaan-stok").json()[0]["satuan"] == "kg"


def test_validasi_data_tidak_valid(client):
    assert client.post("/api/barang", json={"nama_barang": "", "jumlah_stok": 1, "batas_minimum": 1}).status_code == 422
    assert tambah(client, stok=-5).status_code == 422
    assert client.post("/api/barang", json={"nama_barang": "X"}).status_code == 422


def test_stok_mencukupi(client):
    tambah(client, stok=20, minimum=10)
    hasil = client.get("/api/pemeriksaan-stok").json()
    assert hasil[0]["status"] == "Stok Mencukupi"
    assert client.get("/api/rekomendasi").json()["data"] == []


def test_stok_rendah_dan_rekomendasi(client):
    tambah(client, stok=10, minimum=10)
    assert client.get("/api/pemeriksaan-stok").json()[0]["status"] == "Stok Rendah"
    rek = client.get("/api/rekomendasi").json()["data"]
    assert len(rek) == 1 and rek[0]["jumlah_saran"] == 10


def test_pembaruan_stok_memeriksa_ulang(client):
    id_ = tambah(client, stok=20, minimum=10).json()["id_barang"]
    assert client.get("/api/rekomendasi").json()["data"] == []
    assert client.put(f"/api/stok/{id_}", json={"jumlah_stok": 3}).status_code == 200
    assert client.get("/api/pemeriksaan-stok").json()[0]["status"] == "Stok Rendah"
    assert len(client.get("/api/rekomendasi").json()["data"]) == 1
    client.put(f"/api/stok/{id_}", json={"jumlah_stok": 50})
    assert client.get("/api/rekomendasi").json()["data"] == []
    riwayat = client.get(f"/api/stok/{id_}/riwayat").json()
    assert [r["stok_sesudah"] for r in riwayat] == [50, 3, 20]


def test_stok_negatif_ditolak_dan_data_tetap(client):
    id_ = tambah(client, stok=7).json()["id_barang"]
    assert client.put(f"/api/stok/{id_}", json={"jumlah_stok": -1}).status_code == 422
    assert client.get("/api/stok").json()[0]["jumlah_stok"] == 7


def test_barang_belum_terdaftar(client):
    assert client.put("/api/stok/999", json={"jumlah_stok": 1}).status_code == 404
    assert client.put("/api/barang/999", json={"nama_barang": "X"}).status_code == 404


def test_hapus_barang_membersihkan_master_tetapi_menyimpan_log_aktivitas(client):
    id_ = tambah(client, stok=2, minimum=3).json()["id_barang"]
    client.post(f"/api/stok/{id_}/transaksi", json={"jenis": "penjualan", "jumlah": 1})

    response = client.delete(f"/api/barang/{id_}")

    assert response.status_code == 204
    assert client.get("/api/barang").json() == []
    assert client.get("/api/stok").json() == []
    assert client.get("/api/rekomendasi").json()["data"] == []
    assert client.get(f"/api/stok/{id_}/riwayat").status_code == 404
    activities = client.get("/api/aktivitas").json()
    assert len(activities) == 2
    assert all(item["nama_barang"] == "Beras" and item["id_barang"] is None for item in activities)
    summary = client.get("/api/ringkasan-operasional").json()
    assert summary["unit_terjual_hari_ini"] == 1


def test_hapus_barang_tidak_terdaftar(client):
    assert client.delete("/api/barang/999").status_code == 404


def test_ubah_batas_minimum_memicu_pemeriksaan(client):
    id_ = tambah(client, stok=20, minimum=10).json()["id_barang"]
    client.put(f"/api/barang/{id_}", json={"batas_minimum": 25})
    assert client.get("/api/pemeriksaan-stok").json()[0]["status"] == "Stok Rendah"


def test_kode_barang_duplikat(client):
    assert tambah(client, kode_barang="B01").status_code == 201
    assert tambah(client, nama="Gula", kode_barang="B01").status_code == 409


def test_transaksi_penjualan_restok_dan_ringkasan_harian(client):
    id_ = tambah(client, stok=10).json()["id_barang"]
    penjualan = client.post(
        f"/api/stok/{id_}/transaksi", json={"jenis": "penjualan", "jumlah": 3}
    )
    restok = client.post(
        f"/api/stok/{id_}/transaksi", json={"jenis": "restok", "jumlah": 4}
    )

    assert penjualan.status_code == restok.status_code == 200
    assert restok.json()["jumlah_stok"] == 11
    summary = client.get("/api/ringkasan-operasional").json()
    assert summary["unit_terjual_hari_ini"] == 3
    assert summary["unit_restok_hari_ini"] == 4
    assert summary["total_aktivitas_hari_ini"] == 3

    history = client.get("/api/aktivitas", params={"tanggal": date.today().isoformat()}).json()
    assert {item["jenis"] for item in history} == {"barang_ditambahkan", "penjualan", "restok"}
    assert history[0]["waktu_aktivitas"]
    filtered = client.get("/api/aktivitas", params={"jenis": "penjualan", "q": "Beras"}).json()
    assert len(filtered) == 1 and filtered[0]["jumlah"] == 3


def test_penjualan_melebihi_stok_ditolak_tanpa_mengubah_barang(client):
    id_ = tambah(client, stok=2).json()["id_barang"]
    r = client.post(
        f"/api/stok/{id_}/transaksi", json={"jenis": "penjualan", "jumlah": 3}
    )

    assert r.status_code == 409
    assert client.get("/api/stok").json()[0]["jumlah_stok"] == 2
    assert client.get("/api/ringkasan-operasional").json()["total_aktivitas_hari_ini"] == 1
    assert client.post(
        f"/api/stok/{id_}/transaksi", json={"jenis": "restok", "jumlah": 0}
    ).status_code == 422


def test_reset_ringkasan_tidak_menghapus_riwayat(client):
    id_ = tambah(client, stok=5).json()["id_barang"]
    client.post(f"/api/stok/{id_}/transaksi", json={"jenis": "restok", "jumlah": 3})

    reset = client.post("/api/aktivitas/reset-hari-ini")
    assert reset.status_code == 200
    summary = client.get("/api/ringkasan-operasional").json()
    assert summary["unit_terjual_hari_ini"] == 0
    assert summary["unit_restok_hari_ini"] == 0
    assert summary["total_aktivitas_hari_ini"] == 0

    history = client.get("/api/aktivitas", params={"tanggal": date.today().isoformat()}).json()
    assert len(history) == 2
    assert client.get("/api/barang").json()[0]["jumlah_stok"] == 8

    client.post(f"/api/stok/{id_}/transaksi", json={"jenis": "penjualan", "jumlah": 1})
    summary = client.get("/api/ringkasan-operasional").json()
    assert summary["unit_terjual_hari_ini"] == 1
    assert summary["total_aktivitas_hari_ini"] == 1


def test_perubahan_batas_minimum_dicatat(client):
    id_ = tambah(client).json()["id_barang"]
    r = client.put(f"/api/barang/{id_}", json={"batas_minimum": 15})

    assert r.status_code == 200
    activities = client.get(
        "/api/aktivitas", params={"jenis": "batas_minimum_diubah"}
    ).json()
    assert len(activities) == 1
    assert "10 -> 15 kg" in activities[0]["detail"]


def test_penyesuaian_stok_manual_masuk_ke_riwayat_aktivitas(client):
    id_ = tambah(client, stok=7).json()["id_barang"]
    assert client.put(f"/api/stok/{id_}", json={"jumlah_stok": 9}).status_code == 200

    activities = client.get(
        "/api/aktivitas", params={"jenis": "penyesuaian_stok"}
    ).json()
    assert len(activities) == 1
    assert activities[0]["stok_sebelum"] == 7
    assert activities[0]["stok_sesudah"] == 9


def test_migrasi_riwayat_stok_lama_idempoten(client):
    id_ = tambah(client).json()["id_barang"]
    with sqlite3.connect(os.environ["INVENTRA_DB"]) as conn:
        conn.execute(
            "INSERT INTO riwayat_stok (id_barang, stok_sebelum, stok_sesudah, waktu_perubahan)"
            " VALUES (?, ?, ?, ?)",
            (id_, 20, 18, "2026-01-01T10:00:00+00:00"),
        )
        conn.execute("DROP TABLE activity_logs")

    from app.database import init_db

    init_db()
    init_db()
    activities = client.get(
        "/api/aktivitas", params={"jenis": "penyesuaian_stok", "q": "Beras"}
    ).json()
    assert len(activities) == 1
    assert activities[0]["stok_sesudah"] == 18


def test_beranda_tersaji(client):
    r = client.get("/")
    assert r.status_code == 200 and "INVENTRA" in r.text
    assert "Transaksi Cepat" in r.text and "Riwayat Aktivitas" in r.text
    assert "data-delete-id" in r.text
