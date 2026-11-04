"""Skema request (validasi data, modul Validasi Data)."""
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class BarangCreate(BaseModel):
    nama_barang: str = Field(..., min_length=1, max_length=120)
    kode_barang: Optional[str] = Field(None, max_length=40)
    kategori: Optional[str] = Field(None, max_length=60)
    satuan: Optional[str] = Field("pcs", max_length=20)
    jumlah_stok: float = Field(..., ge=0)
    batas_minimum: float = Field(..., ge=0)

    @field_validator("nama_barang")
    @classmethod
    def _nama_tidak_kosong(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("nama_barang tidak boleh kosong")
        return v


class BarangUpdate(BaseModel):
    nama_barang: Optional[str] = Field(None, min_length=1, max_length=120)
    kode_barang: Optional[str] = Field(None, max_length=40)
    kategori: Optional[str] = Field(None, max_length=60)
    satuan: Optional[str] = Field(None, max_length=20)
    batas_minimum: Optional[float] = Field(None, ge=0)


class StokUpdate(BaseModel):
    jumlah_stok: float = Field(..., ge=0)
