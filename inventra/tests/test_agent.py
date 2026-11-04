"""Pengujian unit agen: sesuai Rencana Pengujian proposal."""
import pytest

from app.agent import (
    STATUS_MENCUKUPI, STATUS_RENDAH, STATUS_TIDAK_VALID,
    buat_rekomendasi, jalankan_agen, periksa_barang,
)


def test_stok_mencukupi():
    h = periksa_barang(1, "Beras", 20, 10)
    assert h.status == STATUS_MENCUKUPI
    assert buat_rekomendasi(h) is None


def test_stok_rendah_di_bawah_batas():
    h = periksa_barang(1, "Beras", 5, 10)
    assert h.status == STATUS_RENDAH
    r = buat_rekomendasi(h)
    assert r is not None and r.jumlah_saran == 15  # target 20 - stok 5


def test_stok_sama_dengan_batas_dianggap_rendah():
    assert periksa_barang(1, "Gula", 4, 4).status == STATUS_RENDAH


def test_stok_nol_rendah():
    h = periksa_barang(1, "Telur", 0, 3)
    assert h.status == STATUS_RENDAH
    assert buat_rekomendasi(h).jumlah_saran > 0


def test_batas_minimum_nol_tetap_ada_saran_positif():
    r = buat_rekomendasi(periksa_barang(1, "Lilin", 0, 0))
    assert r is not None and r.jumlah_saran > 0


@pytest.mark.parametrize(
    "nama,stok,minimum",
    [("", 5, 5), ("  ", 5, 5), (None, 5, 5), ("X", None, 5), ("X", 5, None),
     ("X", -1, 5), ("X", 5, -2), ("X", "banyak", 5), ("X", True, 5)],
)
def test_data_tidak_valid_tanpa_rekomendasi(nama, stok, minimum):
    h = periksa_barang(1, nama, stok, minimum)
    assert h.status == STATUS_TIDAK_VALID
    assert buat_rekomendasi(h) is None


def test_jalankan_agen_campuran():
    data = [
        {"id_barang": 1, "nama_barang": "A", "jumlah_stok": 1, "batas_minimum": 2},
        {"id_barang": 2, "nama_barang": "B", "jumlah_stok": 9, "batas_minimum": 2},
        {"id_barang": 3, "nama_barang": "C", "jumlah_stok": None, "batas_minimum": 2},
    ]
    hasil, rekom = jalankan_agen(data)
    assert [h.status for h in hasil] == [STATUS_RENDAH, STATUS_MENCUKUPI, STATUS_TIDAK_VALID]
    assert [r.nama_barang for r in rekom] == ["A"]


def test_konsisten_untuk_data_sama():
    a = periksa_barang(1, "A", 3, 5)
    b = periksa_barang(1, "A", 3, 5)
    assert a == b
