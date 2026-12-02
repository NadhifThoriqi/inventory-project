"""
Module:
    services/transactions.py
Deskripsi:
    Logika bisnis transaksi stok: mencatat barang masuk/keluar sekaligus
    memperbarui stok barang, serta membaca riwayat transaksi.
"""

from datetime import datetime, time, timedelta
from typing import Sequence, Any
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from sqlalchemy.sql.elements import Label
from sqlmodel import select, col, and_
from sqlmodel.ext.asyncio.session import AsyncSession

from ..core.config import settings
from ..core.errors import ConflictError
from ..core.enums import TypeMutasi
from ..schemas.transaction import INT4_MAX
from ..models.item import Item
from ..models.transaction import Transaction
from ..models.auth import Auth
from ..schemas.transaction import (TransactionCreate,
                                   TransactionSearch,
                                   TransactionShow)
from ..db.utils import save_db, show_db


async def create_transaction(
    data: TransactionCreate,
    user: Auth,
    session: AsyncSession,
    client_ref: str | None = None
) -> TransactionShow:
    """
    Mencatat transaksi stok dan memperbarui stok barang.

    Baris barang dikunci (SELECT ... FOR UPDATE) selama proses, sehingga dua
    transaksi bersamaan untuk barang yang sama dijalankan bergantian, bukan
    saling menimpa (mencegah race condition pada stok). Pengunci hanya
    berpengaruh di PostgreSQL; SQLite mengabaikannya.

    Aturan:
    - "out": ditolak jika stok kurang dari jumlah yang diminta.
    - "in": stok bertambah.
    Perubahan stok dan catatan transaksi disimpan dalam satu commit.

    Args:
        data (TransactionCreate): item_id, type, quantity, dan notes.
        user (Auth): Objek pengguna yang mencatat.
        session (AsyncSession): Sesi database async.

    Returns:
        TransactionShow: Catatan transaksi yang tersimpan.

    Raises:
        HTTPException: 404 jika barang tidak ada; 400 jika stok tidak mencukupi.
    """

    # 0. Idempotensi: kunci yang sama dari pengguna yang sama -> kembalikan transaksi lama
    if client_ref:
        lama = (await session.exec(
            select(Transaction).where(Transaction.user_id == user.id, Transaction.client_ref == client_ref)
        )).first()
        if lama:
            return TransactionShow(**lama.model_dump(), created_by=user.name)

    # 1. Ambil item dari database
    stmt = select(Item).where(Item.id == data.item_id).with_for_update()
    item = (await session.exec(stmt)).first()
    
    if not item:
        raise HTTPException(status_code=404, detail="Item tidak ditemukan")

    # 2. Logika Mutasi Stok & Validasi Kecukupan
    if data.type == TypeMutasi.OUT:
        if item.stock < data.quantity:
            raise HTTPException(
                status_code=400, 
                detail=f"Stok tidak mencukupi. Stok saat ini: {item.stock}"
            )
        item.stock -= data.quantity
    elif data.type == TypeMutasi.IN:
        if item.stock + data.quantity > INT4_MAX:
            raise HTTPException(status_code=400, detail="Stok melebihi batas maksimum yang bisa disimpan.")
        item.stock += data.quantity

    # 3. Buat instance Transaction
    new_transaction = Transaction(
        item_id=data.item_id,
        user_id=user.id,
        type=data.type,
        quantity=data.quantity,
        notes=data.notes,
        client_ref=client_ref,
    )

    # 4. Simpan perubahan stok item dan record transaksi baru
    session.add(item)
    try:
        await save_db(session, new_transaction)
    except ConflictError:
        # Dua permintaan dengan kunci sama bersamaan: yang kalah mengembalikan milik pemenang
        if client_ref:
            lama = (await session.exec(
                select(Transaction).where(Transaction.user_id == user.id, Transaction.client_ref == client_ref)
            )).first()
            if lama:
                return TransactionShow(**lama.model_dump(), created_by=user.name)
        raise
    return TransactionShow(
        **new_transaction.model_dump(),
        created_by=user.name   # `user` sudah objek Auth dari dependency; tak perlu query ulang
    )


async def read_transactions(
    session: AsyncSession,
    max_items: int,
    page: int,
    item_id: int | None = None
) -> Sequence[TransactionShow]:
    """
    Mengambil daftar transaksi.

    Args:
        session (AsyncSession): Sesi database async.
        max_items (int): Jumlah maksimum transaksi per halaman.
        page (int): Nomor halaman.
        item_id (int | None): Jika diisi, hanya transaksi untuk barang itu.

    Returns:
        Sequence[Transaction]: Daftar transaksi (belum ada paginasi).
    """

    created_by: Label[str] = col(Auth.name).label("created_by")
    statement = (
        select(Transaction, created_by)
        .join(Auth, col(Transaction.user_id) == col(Auth.id))
    )
    if item_id is not None:
        statement = statement.where(Transaction.item_id == item_id)
    statement = statement.order_by(col(Transaction.timestamp).desc(), col(Transaction.id).desc())

    transactions = await show_db(session, statement, get_limit=max_items, page=page)
    return [
        TransactionShow(**row[0].model_dump(), created_by=row[1])
        for row in transactions
    ]


async def read_transaction_by_id(
    transaction_id: int,
    session: AsyncSession
) -> TransactionShow:
    """
    Mengambil satu transaksi berdasarkan ID.

    Args:
        transaction_id (int): ID transaksi.
        session (AsyncSession): Sesi database async.

    Returns:
        Transaction: Transaksi yang ditemukan.

    Raises:
        HTTPException: 404 jika transaksi tidak ditemukan.
    """

    created_by: Label[str] = col(Auth.name).label("created_by")
    statement = (
        select(Transaction, created_by)
        .join(Auth, col(Transaction.user_id) == col(Auth.id))
    )

    statement = statement.where(Transaction.id == transaction_id)
    statement = statement.order_by(col(Transaction.timestamp).desc(), col(Transaction.id).desc())
    transactions = (await session.exec(statement)).first()

    if not transactions:
        raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan")
        
    return TransactionShow(**transactions[0].model_dump(), created_by=transactions[1])


async def search_transactions(
    session: AsyncSession,
    search: TransactionSearch,
    get_limit: int,
    get_page: int
) -> list[TransactionShow]:
    """
    Mencari transaksi berdasarkan kriteria tertentu.

    Args:
        session (AsyncSession): Sesi database async.
        search (TransactionSearch): Kriteria pencarian.

    Returns:
        Sequence[Transaction]: Daftar transaksi yang sesuai kriteria.
    """

    created_by: Label[str] = col(Auth.name).label("created_by")

    statement = (
    select(Transaction, created_by)
    .join(Item, col(Transaction.item_id) == col(Item.id))
    .join(Auth, col(Transaction.user_id) == col(Auth.id))
)

    conditions: list[Any] = [] # Kriteria pencarian utama untuk Transaction
    # item_conditions: list[Any] = [] # Kriteria pencarian khusus untuk Item (sku, name)

    if search.sku is not None:
        conditions.append(col(Item.sku).icontains(search.sku, autoescape=True))

    if search.name is not None:
        conditions.append(col(Item.name).icontains(search.name, autoescape=True))

    # if item_conditions:
    #     conditions.append(or_(*item_conditions))

    if search.type is not None:
        conditions.append(col(Transaction.type) == search.type)

    zona = ZoneInfo(settings.timezone)
    if search.start_date is not None:
        awal = datetime.combine(search.start_date, time.min, tzinfo=zona)
        conditions.append(col(Transaction.timestamp) >= awal)

    if search.end_date is not None:   # inklusif: sampai akhir hari end_date
        batas = datetime.combine(search.end_date + timedelta(days=1), time.min, tzinfo=zona)
        conditions.append(col(Transaction.timestamp) < batas)

    # Gabungkan semua kriteria utama dengan AND
    if conditions:
        statement = statement.where(and_(*conditions)).order_by(col(Transaction.timestamp).desc(), col(Transaction.id).desc())

    transactions = await show_db(session, statement, get_limit=get_limit, page=get_page)

    # Hasil kosong adalah jawaban yang sah (200 + daftar kosong), bukan error 404.

    return [
        TransactionShow(**row[0].model_dump(), created_by=row[1])
        for row in transactions
    ]
