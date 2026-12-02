"""Fixture bersama. Memakai SQLite sementara + klien ASGI; tidak butuh PostgreSQL."""

import os
import secrets
import tempfile
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any

# Harus diset SEBELUM `main` diimpor (config dibaca saat impor).
_TMP = tempfile.mkdtemp(prefix="inventory-test-")
os.environ.update({
    "DATABASE_URL": f"sqlite+aiosqlite:///{_TMP}/test.db",
    "SECRET_KEY": secrets.token_urlsafe(64),
    "YOURNAME": "Admin Uji",
    "EMAIL": "admin@contoh.com",
    "PASSWORD": "Admin-Kuat-9876!",
    "ALLOWED_ORIGINS": "http://localhost:8000,https://inventory.contoh.com",
    "DEBUG": "true",
    "HTTPS": "false",
    "TIMEZONE": "UTC",
})

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

ADMIN = {"email": "admin@contoh.com", "password": "Admin-Kuat-9876!"}
PASSWORD = "Passw0rd!x"
A, I, T = "/thorix-api/v1/auth", "/thorix-api/v1/items", "/thorix-api/v1/transactions"

# Pabrik akun staf: dipanggil di dalam tes -> (email, klien yang sudah login)
MakeStaff = Callable[[], Awaitable[tuple[str, httpx.AsyncClient]]]


def uniq(prefix: str = "x") -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"


@pytest_asyncio.fixture(scope="session")
async def app() -> AsyncGenerator[FastAPI, None]:
    from main import app as fastapi_app
    from backend.db import sessions, seed

    @fastapi_app.get("/thorix-api/boom")
    async def boom() -> None:   # rute uji untuk memicu 500
        raise RuntimeError("uji 500")

    sessions.async_engine.sync_engine.echo = False   # DEBUG=true menyalakan log SQL; terlalu bising untuk tes
    await sessions.create_engine()
    await seed.check_database_is_empty()
    yield fastapi_app
    await sessions.close_engine()


@pytest.fixture(autouse=True)
def _reset_limiter() -> None:
    from backend.core.limiter import limiter, bersihkan_semua_gagal
    limiter.reset()
    bersihkan_semua_gagal()


def new_client(app: FastAPI, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://localhost",
        headers=headers or {"Accept": "application/json"},
    )


@pytest_asyncio.fixture(scope="session")
async def admin(app: FastAPI) -> httpx.AsyncClient:
    c = new_client(app)
    r = await c.post(f"{A}/sign-in", json=ADMIN)
    assert r.status_code == 200, r.text
    return c


@pytest_asyncio.fixture
async def make_staff(app: FastAPI, admin: httpx.AsyncClient) -> MakeStaff:
    """Pabrik akun staf: daftar -> disetujui admin -> login. Mengembalikan (email, klien)."""
    async def _make() -> tuple[str, httpx.AsyncClient]:
        email = f"{uniq('staf')}@contoh.com"
        c = new_client(app)
        r = await c.post(f"{A}/sign-up", json={"name": "Staf Uji", "email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        r = await admin.post(f"{A}/verify-email", json={"email": email, "is_verified": True})
        assert r.status_code == 200, r.text
        r = await c.post(f"{A}/sign-in", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return email, c
    return _make


@pytest_asyncio.fixture
async def item(admin: httpx.AsyncClient) -> dict[str, Any]:
    """Barang baru dengan SKU unik."""
    sku = uniq("SKU").upper()
    r = await admin.post(f"{I}/", json={"sku": sku, "name": f"Barang {sku}", "min_stock": 1})
    assert r.status_code == 200, r.text
    return r.json()
