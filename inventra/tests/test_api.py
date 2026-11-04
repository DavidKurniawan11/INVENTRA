"""Pengujian integrasi API (aplikasi web + database + agen)."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("INVENTRA_DB", str(tmp_path / "test.db"))
    from app.main import app
    with TestClient(app) as c:
        yield c


def tambah(client, nama="Beras", stok=20, minimum=10, **extra):
    return client.post("/api/barang", json={
        "nama_barang": nama, "jumlah_stok": stok, "batas_minimum": minimum, "satuan": "kg", **extra,
    })


def test_input_data_lengkap(client):
    r = tambah(client)
    assert r.status_code == 201
    assert r.json()["nama_barang"] == "Beras"
    assert client.get("/api/barang").json()[0]["jumlah_stok"] == 20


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


def test_ubah_batas_minimum_memicu_pemeriksaan(client):
    id_ = tambah(client, stok=20, minimum=10).json()["id_barang"]
    client.put(f"/api/barang/{id_}", json={"batas_minimum": 25})
    assert client.get("/api/pemeriksaan-stok").json()[0]["status"] == "Stok Rendah"


def test_kode_barang_duplikat(client):
    assert tambah(client, kode_barang="B01").status_code == 201
    assert tambah(client, nama="Gula", kode_barang="B01").status_code == 409


def test_beranda_tersaji(client):
    r = client.get("/")
    assert r.status_code == 200 and "INVENTRA" in r.text
