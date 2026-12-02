"""
Module:
    core/security.py
Deskripsi:
    Menyediakan utilitas keamanan inti aplikasi, meliputi:
    - Hashing dan verifikasi password menggunakan bcrypt.
    - Pembuatan dan dekoding JWT access token.
    - Ekstraksi token dari request (cookie atau Authorization header).
    - Validasi pengguna aktif dari token JWT.
"""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from collections.abc import Awaitable, Callable, Sequence
from typing import cast

import bcrypt
import jwt
from pydantic import ValidationError
from fastapi import HTTPException, status, Cookie, Header, Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from ..models.auth import Auth, BlacklistToken
from ..db.sessions import get_session
from .enums import Status
from ..schemas.auth import (CookieToken, Logout,
                            CookieRefreshToken)
from .config import settings

ALGORITHM = settings.algorithm  # Algoritma JWT yang digunakan, misal "HS256"


def get_password_hash(
    password: str
) -> str:
    """
    Menghasilkan hash password dengan salt.

    Format penyimpanan:
    salt$hash

    Args:
        password (str): Password plaintext yang akan di-hash.

    Returns:
        str: String hash password yang aman untuk disimpan di database.
    """

    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(pwd_bytes, salt)
    return hashed.decode("utf-8")


def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:
    """
    Verifikasi password saat login.

    Args:
        plain_password (str): Password plaintext yang dimasukkan pengguna.
        hashed_password (str): Hash password yang tersimpan di database.

    Returns:
        bool: True jika password cocok, False jika tidak cocok.
    """

    password_bytes = plain_password.encode("utf-8")
    hashed_bytes = hashed_password.encode("utf-8")
    try:
        return bcrypt.checkpw(password_bytes, hashed_bytes)
    except ValueError:  # mis. password > 72 byte (bcrypt 5.x)
        return False


# bcrypt itu CPU-bound (~250 ms). Dijalankan di thread agar event loop tidak macet,
# dan dibatasi 4 sekaligus supaya banjir login tidak menghabiskan semua thread/CPU.
_BCRYPT_SLOTS = asyncio.Semaphore(4)


async def hash_password_async(password: str) -> str:
    async with _BCRYPT_SLOTS:
        return await asyncio.to_thread(get_password_hash, password)


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    async with _BCRYPT_SLOTS:
        return await asyncio.to_thread(verify_password, plain_password, hashed_password)


def create_access_token(
    data: CookieToken | CookieRefreshToken, expires_delta: timedelta
) -> bytes:
    """
    Membuat JWT access token.

    Isi token berasal dari `data` ditambah klaim "exp" (waktu kedaluwarsa),
    lalu ditandatangani dengan SECRET_KEY memakai algoritma dari settings.

    Args:
        data (CookieToken): Isi token: sub (ID user), email, name, dan type ("access").
        expires_delta (timedelta): Lama token berlaku sejak dibuat.

    Returns:
        str: JWT yang sudah dienkode.
    """
    to_encode = data.model_dump(mode="json")  # Mengambil data dari Pydantic model sebagai dict serta mengubah UUID dan enum menjadi string

    # Gunakan timezone-aware datetime agar lebih akurat dan aman
    expire = datetime.now(timezone.utc) + expires_delta

    # Payload JWT
    to_encode.update({"exp": expire, "jti": uuid.uuid4().hex})

    # Encode menggunakan PyJWT
    encoded_jwt = jwt.encode(
        payload=to_encode,
        key=settings.secret_key,
        algorithm=ALGORITHM
    )
    return encoded_jwt


async def _get_cookie(
    session: AsyncSession,
    return_user_object: bool,
    get_token: str | None = None,
    authorization: str | None = None
) -> CookieToken | CookieRefreshToken | Logout:
    """
    Mengambil token JWT dari request lalu memvalidasinya.

    Urutan: cookie dulu, lalu header "Authorization: Bearer <token>".
    Tanda tangan & masa berlaku diperiksa LEBIH DULU (murah, tanpa database); baru setelah
    lolos, blacklist dicek. Token sembarang tidak lagi memicu query database.

    Raises:
        HTTPException: 401 jika token tidak ada, rusak, kedaluwarsa, atau di-blacklist.
    """

    token = get_token or (
        authorization.split(" ", 1)[1]
        if authorization and authorization.startswith("Bearer ")
        else None
    )
    if not token:
        raise HTTPException(status_code=401, detail="Log in dulu yuk")

    try:
        payload = jwt.decode(jwt=token, key=settings.secret_key, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token sudah kadaluwarsa, silakan login ulang")
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Token rusak atau tidak valid")

    if await session.get(BlacklistToken, token) is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token sudah tidak berlaku (sudah logout)",
        )

    try:
        payload["sub"] = uuid.UUID(payload["sub"])
        if not return_user_object:
            return Logout(token=token)
        if payload.get("type") == "access":
            return CookieToken(**payload)
        return CookieRefreshToken(**payload)
    except (KeyError, ValueError, TypeError, ValidationError):
        raise HTTPException(status_code=401, detail="Token rusak atau tidak valid")


def get_refresh_user(
    return_user_object: bool | None = True
) -> Callable[..., Awaitable[CookieRefreshToken | Logout]]:
    """Pabrik dependency: membaca & memvalidasi refresh token (cookie `refresh_token_inventory` atau header)."""
    async def dependency(
        session: AsyncSession = Depends(get_session), 
        refresh_token_inventory: str | None = Cookie(None), 
        refresh_authorization: str | None = Header(None)
    ) -> CookieRefreshToken | Logout:
        return_object = True if return_user_object is None else return_user_object

        payload = await _get_cookie(session, return_object, refresh_token_inventory, refresh_authorization)
        if isinstance(payload, CookieRefreshToken) and payload.type != "refresh":
            raise HTTPException(
                status_code=401, detail="Tipe token tidak valid untuk login"
        )
        elif isinstance(payload, Logout):
            return payload
        return payload
    
    return dependency


def get_access_user(
    allowed_roles: Sequence[str] | None = None
) -> Callable[..., Awaitable[Auth]]:
    """
    Membuat dependency FastAPI untuk mengambil pengguna yang sedang login.

    Ini fungsi "pabrik": dipanggil saat mendefinisikan endpoint, dan hasilnya
    (fungsi `dependency`) yang dijalankan FastAPI pada setiap request.

        user  = Depends(get_access_user())                           # semua peran
        admin = Depends(get_access_user(allowed_roles=[Role.ADMIN]))  # khusus admin

    Args:
        allowed_roles (Sequence[str] | None): Peran yang diizinkan. None = semua peran.

    Returns:
        Callable: Fungsi dependency async yang mengembalikan objek Auth pemilik token.
    """

    async def dependency(
        session: AsyncSession = Depends(get_session), 
        access_token_inventory: str | None = Cookie(None), 
        authorization: str | None = Header(None),
    ) -> Auth:
        """
        Memvalidasi token pada request ini dan mengembalikan pemiliknya.

        Raises:
            HTTPException: 401 jika belum login, token tidak valid/kedaluwarsa/di-blacklist,
                tipe token bukan "access", atau user tidak ada di database.
        """

        payload: CookieToken = cast(CookieToken, await _get_cookie(session, True, access_token_inventory, authorization))
        # Pastikan tipe token adalah untuk login/access, bukan refresh
        if payload.type != "access":
            raise HTTPException(status_code=401, detail="Tipe token tidak valid untuk login")

        user = await session.get(Auth, payload.sub)
        if not user or user.role != payload.role:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token tidak valid atau sesi telah berubah.",
            )
        
        # Versi token berubah saat password diganti / akun dinonaktifkan / peran diubah
        if user.token_version != payload.ver:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sesi sudah tidak berlaku, silakan masuk lagi.",
            )

        if user.status != Status.AKTIF:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Akun Anda sudah tidak aktif.",
            )

        if allowed_roles and user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Anda tidak memiliki izin untuk mengakses resource ini.",
            )
        
        return user  # Mengembalikan objek Auth

    return dependency

# Hash palsu: dipakai untuk menyamakan waktu respons saat email tidak terdaftar
DUMMY_HASH = get_password_hash("password-palsu-untuk-penyamaan-waktu")