"""Skema request (validasi data, modul Validasi Data)."""
from enum import Enum
import re
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class JenisTransaksi(str, Enum):
    PENJUALAN = "penjualan"
    RESTOK = "restok"


class JenisAktivitas(str, Enum):
    BARANG_DITAMBAHKAN = "barang_ditambahkan"
    PENJUALAN = "penjualan"
    RESTOK = "restok"
    PENYESUAIAN_STOK = "penyesuaian_stok"
    BATAS_MINIMUM_DIUBAH = "batas_minimum_diubah"


class UserRole(str, Enum):
    ADMIN = "ADMIN"
    OPERATOR = "OPERATOR"


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=40)
    password: str = Field(..., min_length=1, max_length=128)


class PasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=40)
    display_name: str = Field(..., min_length=1, max_length=120)
    role: UserRole = UserRole.OPERATOR
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def _username_valid(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,40}", normalized):
            raise ValueError("Username harus 3–40 karakter: huruf, angka, titik, garis bawah, atau tanda hubung.")
        return normalized

    @field_validator("display_name")
    @classmethod
    def _display_name_not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Nama tampilan tidak boleh kosong.")
        return value


class UserUpdate(BaseModel):
    username: Optional[str] = Field(None, min_length=3, max_length=40)
    display_name: Optional[str] = Field(None, min_length=1, max_length=120)
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None

    @field_validator("username")
    @classmethod
    def _username_valid(cls, value: str | None) -> str | None:
        if value is None:
            return value
        normalized = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,40}", normalized):
            raise ValueError("Username harus 3–40 karakter: huruf, angka, titik, garis bawah, atau tanda hubung.")
        return normalized

    @field_validator("display_name")
    @classmethod
    def _display_name_not_empty(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Nama tampilan tidak boleh kosong.")
        return value


class PasswordReset(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


class ProfileUpdate(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=120)

    @field_validator("display_name")
    @classmethod
    def _profile_name_not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Nama tampilan tidak boleh kosong.")
        return value


class AssistantQuestion(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    conversation_id: Optional[int] = Field(None, gt=0)

    @field_validator("question")
    @classmethod
    def _question_not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Pertanyaan tidak boleh kosong.")
        return value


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


class TransaksiStok(BaseModel):
    jenis: JenisTransaksi
    jumlah: float = Field(..., gt=0, allow_inf_nan=False)
