"""
Module:
    schemas/transaction.py
Deskripsi:
    Skema Pydantic untuk transaksi stok: body request dan respons API.
"""

from datetime import date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, Field, ConfigDict, StringConstraints, model_validator
from ..core.enums import TypeMutasi

INT4_MAX = 2_147_483_647


class TransactionCreate(BaseModel):
    """Body request pencatatan transaksi stok."""

    item_id: int = Field(gt=0, le=INT4_MAX)
    type: TypeMutasi
    quantity: int = Field(gt=0, le=INT4_MAX, description="Kuantitas harus lebih dari 0")
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class TransactionShow(BaseModel):
    """Respons data transaksi."""

    id: int
    item_id: int
    created_by: str
    type: TypeMutasi
    quantity: int
    notes: str | None = None
    timestamp: datetime
    model_config = ConfigDict(from_attributes=True)


class TransactionSearch(BaseModel):
    """
    Body request pencarian transaksi.

    start_date / end_date adalah TANGGAL (YYYY-MM-DD), keduanya inklusif, dan
    ditafsirkan dalam zona waktu aplikasi (settings.timezone).
    """

    sku: str | None = Field(default=None, max_length=100)
    type: TypeMutasi | None = None
    name: str | None = Field(default=None, max_length=255)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def check_criteria(self) -> Self:
        if not any([self.sku, self.name, self.type, self.start_date, self.end_date]):
            raise ValueError("Harap isi setidaknya satu kriteria pencarian")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date tidak boleh setelah end_date")
        return self
