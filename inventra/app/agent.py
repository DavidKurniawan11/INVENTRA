"""Agen cerdas INVENTRA berbasis aturan bisnis (BR-01 s.d. BR-08).

Modul ini murni (tanpa database/HTTP) sehingga mudah diuji.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Optional

STATUS_RENDAH = "Stok Rendah"
STATUS_MENCUKUPI = "Stok Mencukupi"
STATUS_TIDAK_VALID = "Data Tidak Valid"

# Aturan jumlah saran pembelian: pulihkan stok hingga batas_minimum * multiplier.
# Nilai ini hanya saran; keputusan akhir tetap di tangan pengguna (BR-07).
TARGET_MULTIPLIER = 2


@dataclass
class HasilPemeriksaan:
    id_barang: Optional[int]
    nama_barang: str
    jumlah_stok: Optional[float]
    batas_minimum: Optional[float]
    status: str
    pesan: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Rekomendasi:
    id_barang: Optional[int]
    nama_barang: str
    alasan: str
    jumlah_saran: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_valid_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value >= 0
    )


def periksa_barang(
    id_barang: Optional[int],
    nama_barang: Any,
    jumlah_stok: Any,
    batas_minimum: Any,
) -> HasilPemeriksaan:
    """Periksa satu barang.

    BR-01/BR-06: data tidak lengkap/tidak valid tidak diberi rekomendasi.
    BR-03: stok <= batas minimum  -> Stok Rendah.
    """
    nama = (nama_barang or "").strip() if isinstance(nama_barang, str) else ""
    if not nama:
        return HasilPemeriksaan(id_barang, "", None, None, STATUS_TIDAK_VALID,
                                "Nama barang kosong; data perlu diperiksa.")
    if not _is_valid_number(jumlah_stok) or not _is_valid_number(batas_minimum):
        return HasilPemeriksaan(
            id_barang, nama, None, None, STATUS_TIDAK_VALID,
            "Jumlah stok atau batas minimum tidak tersedia/tidak valid; data perlu diperiksa.",
        )
    if jumlah_stok <= batas_minimum:
        return HasilPemeriksaan(
            id_barang, nama, jumlah_stok, batas_minimum, STATUS_RENDAH,
            f"Stok ({jumlah_stok:g}) berada pada atau di bawah batas minimum ({batas_minimum:g}).",
        )
    return HasilPemeriksaan(
        id_barang, nama, jumlah_stok, batas_minimum, STATUS_MENCUKUPI,
        f"Stok ({jumlah_stok:g}) masih di atas batas minimum ({batas_minimum:g}).",
    )


def buat_rekomendasi(
    hasil: HasilPemeriksaan, target_multiplier: float = TARGET_MULTIPLIER
) -> Optional[Rekomendasi]:
    """BR-04/BR-05: rekomendasi hanya untuk stok rendah dan berbasis aturan."""
    if hasil.status != STATUS_RENDAH:
        return None
    target = max(hasil.batas_minimum * target_multiplier, hasil.batas_minimum + 1)
    jumlah = round(target - hasil.jumlah_stok, 2)
    return Rekomendasi(
        id_barang=hasil.id_barang,
        nama_barang=hasil.nama_barang,
        alasan=hasil.pesan + " Pertimbangkan pembelian kembali.",
        jumlah_saran=jumlah,
    )


def jalankan_agen(daftar_barang: list[dict[str, Any]]):
    """Jalankan INVENTRA-AGENT untuk seluruh barang.

    Mengembalikan (daftar HasilPemeriksaan, daftar Rekomendasi).
    """
    hasil_list: list[HasilPemeriksaan] = []
    rekom_list: list[Rekomendasi] = []
    for b in daftar_barang:
        hasil = periksa_barang(
            b.get("id_barang"), b.get("nama_barang"),
            b.get("jumlah_stok"), b.get("batas_minimum"),
        )
        hasil_list.append(hasil)
        rekom = buat_rekomendasi(hasil)
        if rekom:
            rekom_list.append(rekom)
    return hasil_list, rekom_list
