"""
Module:
    schemas/item.py
Deskripsi:
    Skema Pydantic untuk data barang: bentuk body request dan respons API.
"""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

INT4_MAX = 2_147_483_647   # batas kolom INTEGER PostgreSQL

Sku = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=100)]
NamaBarang = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Keterangan = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]


class ItemBase(BaseModel):
    """Field yang boleh dikirim klien saat membuat barang (sudah dibatasi panjang/rentangnya)."""

    sku: Sku
    name: NamaBarang
    min_stock: int = Field(default=0, ge=0, le=INT4_MAX)
    description: Keterangan | None = None


class ItemCreate(ItemBase):
    """Body request tambah barang. `id` dan `stock` tidak bisa diisi klien."""


class ItemRead(BaseModel):
    """Respons data barang. Sengaja TANPA batasan input agar data lama tetap bisa dibaca."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    name: str
    stock: int
    min_stock: int
    description: str | None = None


class ItemSearch(BaseModel):
    """Body request pencarian barang (nama atau SKU, tanpa peduli huruf besar/kecil)."""

    model_config = ConfigDict(str_strip_whitespace=True)
    search: str = Field(min_length=1, max_length=100)


class ItemUpdate(BaseModel):
    """Body ubah barang. Hanya field yang dikirim yang diubah; null hanya boleh untuk description."""

    sku: Sku | None = None
    name: NamaBarang | None = None
    min_stock: int | None = Field(default=None, ge=0, le=INT4_MAX)
    description: Keterangan | None = None

    @model_validator(mode="after")
    def _tolak_null_eksplisit(self) -> Self:
        for nama in ("sku", "name", "min_stock"):
            if nama in self.model_fields_set and getattr(self, nama) is None:
                raise ValueError(f"'{nama}' tidak boleh null")
        return self
