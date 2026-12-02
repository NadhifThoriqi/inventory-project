"""
Module:
    api/v1/transactions.py
Deskripsi:
    Endpoint HTTP untuk transaksi stok (barang masuk/keluar). Butuh login.

Endpoints (prefix /thorix-api/v1/transactions):
    POST /                   - Catat transaksi baru dan sesuaikan stok barang.
    GET  /                   - Daftar transaksi (opsional ?item_id=).
    GET  /{transaction_id}   - Detail satu transaksi.
"""

from typing import Sequence

from fastapi import APIRouter, Depends, Request, Query, Header
from sqlmodel.ext.asyncio.session import AsyncSession

from ...db.sessions import get_session
from ...core.security import get_access_user
from ...core.limiter import (limit, LIMIT_WRITE,
                             LIMIT_READ)
from ...models.auth import Auth
from ...schemas.transaction import (TransactionCreate,
                                    TransactionSearch,
                                    TransactionShow)
from ...services.transactions import (
    create_transaction as service_create,
    read_transactions as service_read_all,
    read_transaction_by_id as service_read_by_id,
    search_transactions as service_search
)


router = APIRouter(
    prefix="/transactions",
    tags=["Transactions"],
)


@router.post("/", response_model=TransactionShow)
@limit(LIMIT_WRITE)
async def create_transaction(
    request: Request,
    transaction: TransactionCreate,
    session: AsyncSession = Depends(get_session),
    user: Auth = Depends(get_access_user()),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", min_length=8, max_length=64),
) -> TransactionShow:
    """
    Mencatat transaksi stok dan memperbarui stok barang dalam satu langkah.

    Pelaku transaksi diambil dari pengguna yang sedang login.

    Header opsional `Idempotency-Key` (8–64 karakter, unik per pengguna): bila permintaan yang sama
    terkirim ulang (klik ganda / retry jaringan), transaksi lama dikembalikan, bukan dibuat lagi.

    Args:
        transaction (TransactionCreate): item_id, type ("in"/"out"), quantity (> 0), dan notes (opsional).

    Returns:
        TransactionShow: Catatan transaksi yang tersimpan.

    Raises:
        HTTPException: 404 jika barang tidak ada; 400 jika stok tidak cukup untuk transaksi "out".
    """
    return await service_create(transaction, user, session, idempotency_key)


@router.get("/", response_model=Sequence[TransactionShow])
@limit(LIMIT_READ)
async def read_transactions(
    request: Request,
    item_id: int | None = None,
    session: AsyncSession = Depends(get_session),
    user: Auth = Depends(get_access_user()),
    max_items: int = Query(10, ge=1, le=100, alias="limit"),
    page: int = Query(1, ge=1)
) -> Sequence[TransactionShow]:
    """
    Menampilkan daftar transaksi.

    Args:
        item_id (int | None): Jika diisi, hanya transaksi untuk barang itu. Bawaan semua.

    Returns:
        Sequence[Transaction]: Daftar transaksi.
    """
    return await service_read_all(session, max_items, page, item_id)


@router.get("/{transaction_id}", response_model=TransactionShow)
@limit(LIMIT_READ)
async def read_transaction(
    request: Request,
    transaction_id: int,
    session: AsyncSession = Depends(get_session),
    user: Auth = Depends(get_access_user()),
) -> TransactionShow:
    """
    Menampilkan detail satu transaksi.

    Args:
        transaction_id (int): ID transaksi.

    Raises:
        HTTPException: 404 jika transaksi tidak ditemukan.
    """
    return await service_read_by_id(transaction_id, session)

@router.post("/search/", response_model=Sequence[TransactionShow])
@limit(LIMIT_READ)
async def search_transactions(
    request: Request,
    search: TransactionSearch,
    session: AsyncSession = Depends(get_session),
    user: Auth = Depends(get_access_user()),
    max_items: int = Query(10, ge=1, le=100, alias="limit"),
    page: int = Query(1, ge=1)
) -> Sequence[TransactionShow]:
    """
    Mencari transaksi berdasarkan kriteria tertentu.

    Args:
        session (AsyncSession): Sesi database async.
        search (TransactionSearch): Kriteria pencarian, seperti sku, type, name, start_date, dan end_date.
        max_items (int): Jumlah maksimum transaksi per halaman.
        page (int): Nomor halaman.

    Returns:
        Sequence[Transaction]: Daftar transaksi yang sesuai dengan kriteria pencarian.
    """
    return await service_search(session, search, max_items, page)