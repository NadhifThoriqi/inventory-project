"""
Module:
    services/auth.py
Deskripsi:
    Logika bisnis autentikasi: pendaftaran, login (JWT di cookie HttpOnly),
    logout (blacklist token), verifikasi dan pengelolaan akun oleh admin.
    Dipanggil oleh endpoint di api/v1/auth.py.
Author:
    Nadhif Thoriqi
"""

import uuid
import jwt
from typing import Sequence
from datetime import timedelta, datetime, timezone

from fastapi import HTTPException, Response, status
# from sqlalchemy import ScalarResult
from sqlmodel import select, col, func, delete
from sqlmodel.ext.asyncio.session import AsyncSession

from ..core.security import (create_access_token, DUMMY_HASH,
                             hash_password_async, verify_password_async)
from ..core.enums import Status, Role, FilterAkun
from ..db.utils import save_db
from ..core.errors import ConflictError
from ..core.config import settings
from ..core.limiter import sisa_waktu_kunci, catat_gagal, reset_gagal
from .audit import catat
from ..models.auth import Auth, BlacklistToken
from ..schemas.auth import (
    EditStatus, SignIn,
    SignUp, EditProfile,
    VerifyEmail, CookieToken,
    CookieRefreshToken, ChangePassword
)


async def sign_up(
    data_in: SignUp,
    session: AsyncSession
) -> dict[str, str]:
    """
    Mendaftarkan akun baru ke antrean verifikasi.

    Respons SELALU sama, baik email baru maupun sudah terdaftar, supaya orang luar tidak
    bisa menebak email siapa saja yang punya akun. Hash password tetap dihitung di kedua
    kasus agar waktu respons tidak membocorkan perbedaannya.

    Raises:
        HTTPException: 503 jika antrean pendaftaran sudah penuh (settings.max_pending_signups).
    """

    pesan = {
        "status": "success",
        "message": "Pendaftaran diterima. Bila email ini belum terdaftar, akun akan menunggu persetujuan admin.",
    }

    hashed_password = await hash_password_async(data_in.password)

    existing_user = (await session.exec(select(Auth).where(Auth.email == data_in.email))).first()
    if existing_user:
        return pesan

    antrean = (await session.exec(
        select(func.count()).select_from(Auth).where(col(Auth.is_verified).is_(False))
    )).one()
    if antrean >= settings.max_pending_signups:
        raise HTTPException(
            status_code=503,
            detail="Pendaftaran sedang ditutup sementara karena antrean penuh. Hubungi admin.",
        )

    db_user = Auth(
        name=data_in.name,
        email=data_in.email,
        hashed_password=hashed_password,
        is_verified=False,
    )
    try:
        await save_db(session, db_user)
    except ConflictError:
        pass   # balapan dengan pendaftaran yang sama: hasil akhirnya identik, tetap balas seragam
    return pesan


async def cookies_set(
    response: Response,
    key: str,
    token: str,
    token_delta: timedelta
) -> None:
    """
        # Simpan token ke Cookie (HTTPOnly untuk keamanan)
    """
    max_age_seconds = int(token_delta.total_seconds())
    expire_date = datetime.now(timezone.utc) + token_delta
    # key="access_token_inventory",

    response.set_cookie(
        key=key,
        value=token,
        httponly=True,            # JavaScript tidak bisa mengakses cookie
        max_age=max_age_seconds,  # Integer dalam detik
        expires=expire_date,      # Datetime UTC
        samesite="lax",           # Proteksi dasar CSRF
        secure=settings.https,    # Ubah ke True jika sudah HTTPS
        domain=settings.domain,   # biarkan None, jangan diisi manual
        path="/"                 # ← wajib "/" agar berlaku di semua halaman
    )


async def token(
    user_id: uuid.UUID,
    durasi: int,
    response: Response,
    session: AsyncSession
) -> dict[str, str]:
    """
    Membuat JWT lalu menyimpannya di cookie HttpOnly.

    Keamanan cookie:
    - httponly=True : JavaScript tidak bisa membaca token (proteksi XSS).
    - samesite="lax": proteksi dasar terhadap CSRF.
    - secure        : mengikuti settings.https (True di HTTPS).
    - max_age       : sama dengan masa berlaku token.

    Args:
        user_id (uuid.UUID): ID pengguna yang menjadi isi `sub` token.
        durasi (int): Masa berlaku token dalam HARI.
        response (Response): Response FastAPI untuk memasang cookie.
        session (AsyncSession): Sesi database untuk mengambil data pengguna.

    Returns:
        dict[str, str]: Pesan "Login berhasil".

    Raises:
        HTTPException: 401 jika user tidak ditemukan.
    """
   
    user = await session.get(Auth, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="User tidak ditemukan.")

    # Sinkronkan durasi JWT dan cookie (dalam satuan detik dan datetime)
    token_delta = timedelta(days=durasi)

    await cookies_set(
        response,
        "refresh_token_inventory",
        str(create_access_token(
            CookieRefreshToken(
                sub=user_id,  # Tetap gunakan ID sebagai acuan utama
                type="refresh",  # Penanda bahwa ini token login biasa, BUKAN token reset password
                ver=user.token_version # dicocokkan saat refresh
            ),
            expires_delta=token_delta
        )),
        token_delta
    )

    token_delta = timedelta(minutes=15)

    await cookies_set(
        response,
        "access_token_inventory",
        str(create_access_token( 
            CookieToken(
                sub=user_id,  # Tetap gunakan ID sebagai acuan utama
                role=user.role,     # Role pengguna untuk otorisasi di endpoint lain
                type="access",  # Penanda bahwa ini token login biasa, BUKAN token reset password
                ver=user.token_version
            ),
            expires_delta=token_delta
        )),
        token_delta
    )


    return {"status": "success", "message": "Login berhasil"}


async def sign_in(
    response: Response,
    request: SignIn,
    session: AsyncSession,
    ip: str
) -> dict[str, str]:
    """
    Memeriksa email dan password lalu memasang cookie login.

    Syarat masuk:
    1. Email terdaftar dan password cocok dengan hash di database.
    2. Akun sudah diverifikasi admin.
    3. Status kerja akun AKTIF.

    Lama sesi: settings.not_remember_token_expire (bawaan 1 hari), atau
    settings.remember_token_expire (bawaan 30 hari) jika request.remember True.

    Args:
        response (Response): Response FastAPI untuk memasang cookie token.
        request (SignIn): email, password, dan remember (body JSON).
        session (AsyncSession): Sesi database async.

    Returns:
        dict[str, str]: Pesan sukses; token ada di cookie, bukan di body.

    Raises:
        HTTPException: 401 jika email/password salah; 403 jika akun belum
            diverifikasi atau tidak aktif.
    """

    terkunci, sisa_detik = sisa_waktu_kunci(request.email, ip)
    if terkunci:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Terlalu banyak percobaan login gagal. Coba lagi dalam {sisa_detik} detik.",
            headers={"Retry-After": str(sisa_detik)},
        )

    # Cari user berdasarkan email
    result = await session.exec(select(Auth).where(Auth.email == request.email))
    user_found = result.first()

    # Selalu jalankan bcrypt (hash palsu bila email tidak ada) agar waktu respons sama
    hash_dicek = user_found.hashed_password if user_found else DUMMY_HASH
    password_cocok = await verify_password_async(request.password, hash_dicek)

    # Validasi user dan password
    if not user_found or not password_cocok:
        catat_gagal(request.email, ip) # Catat percobaan login gagal untuk email ini
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email atau password anda salah",
        )

    # TAMBAHAN: Cek apakah user sudah verifikasi email
    if not user_found.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akun Anda belum disetujui admin.",
        )

    if user_found.status != Status.AKTIF:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akun Anda sudah tidak aktif.",
        )

    durasi = (
        settings.remember_token_expire
        if request.remember
        else settings.not_remember_token_expire
    )

    reset_gagal(request.email, ip)  # Reset catatan gagal login setelah berhasil masuk

    return await token(
        user_id=user_found.id,
        durasi=durasi,
        response=response,
        session=session
        )


async def refresh_token(
    response: Response,
    user: CookieRefreshToken,
    session: AsyncSession
) -> None:
    """
    Menerbitkan access token baru dari refresh token yang sah.

    Raises:
        HTTPException: 401 jika sesi sudah dicabut (versi token tak cocok), 403 jika akun tak aktif.
    """
    auth = await session.get(Auth, user.sub)

    if not auth or auth.token_version != user.ver:
        raise HTTPException(status_code=401, detail="Sesi sudah tidak berlaku, silakan masuk lagi")

    if auth.status != Status.AKTIF or not auth.is_verified:
        raise HTTPException(status_code=403, detail="Akun Anda sudah tidak aktif.")

    token_delta = timedelta(minutes=15)
    
    await cookies_set(
        response,
        "access_token_inventory",
        str(create_access_token( 
            CookieToken(
                sub=auth.id,  # Tetap gunakan ID sebagai acuan utama
                role=auth.role,     # Role pengguna untuk otorisasi di endpoint lain
                type="access",  # Penanda bahwa ini token login biasa, BUKAN token reset password
                ver=auth.token_version
            ),
            expires_delta=token_delta
        )),
        token_delta
    )


async def show_user(
    session: AsyncSession,
    show: FilterAkun,
    limit: int = 50,
    page: int = 1,
) -> Sequence[Auth]:
    """
    Daftar akun untuk admin, dengan paginasi dan urutan tetap (nama, lalu id).

    show: "unverified" (belum disetujui), "all" (semua), atau status kerja
    (aktif/resign/phk/pensiun).
    """

    query = select(Auth)
    if show == "unverified":
        query = query.where(col(Auth.is_verified).is_(False))
    elif show != "all":
        query = query.where(Auth.status == Status(show))

    query = query.order_by(col(Auth.name), col(Auth.id)).limit(limit).offset((page - 1) * limit)
    return (await session.exec(query)).all()


async def edit_auth(
    edit_in: EditProfile,
    session: AsyncSession,
    user: Auth
) -> dict[str, str]:
    """
    Mengubah nama dan/atau email milik pengguna yang sedang login.

    Hanya field yang dikirim (dan bukan null) yang diubah.

    Raises:
        HTTPException: 400 jika tidak ada data atau email sudah dipakai akun lain.
    """

    data = edit_in.model_dump(exclude_unset=True, exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="Tidak ada data yang diubah")

    email_baru = data.get("email")
    if email_baru is not None and email_baru != user.email:
        dipakai = (await session.exec(
            select(Auth).where(Auth.email == email_baru, Auth.id != user.id)
        )).first()
        if dipakai:
            raise HTTPException(status_code=400, detail="Email sudah terdaftar")

    user.sqlmodel_update(data)
    await save_db(session, user, conflict_detail="Email sudah terdaftar")
    return {"status": "success", "message": "Data berhasil diganti"}


async def verify_email(
    data: VerifyEmail,
    session: AsyncSession,
    actor: Auth
) -> dict[str, str]:
    """
    (Admin) Menyetujui (is_verified=true) atau mencabut persetujuan (false) sebuah akun.

    Mencabut persetujuan juga mematikan semua sesi akun tersebut.

    Raises:
        HTTPException: 404 jika email tidak ditemukan.
    """

    result = await session.exec(select(Auth).where(Auth.email == data.email))
    user_found = result.first()

    if not user_found:
        raise HTTPException(status_code=404, detail="Email tidak ditemukan")

    user_found.is_verified = data.is_verified
    if not data.is_verified:
        user_found.token_version += 1          # verifikasi dicabut -> sesi lama ikut mati
    catat(session, actor.id, "akun.verifikasi", "auth", user_found.id,
          {"email": user_found.email, "is_verified": data.is_verified})
    await save_db(session, user_found)

    pesan = "Akun berhasil diverifikasi" if data.is_verified else "Verifikasi akun dicabut"
    return {"status": "success", "message": pesan}


async def sign_out_account(
    response: Response,
    refresh_token: str | None,
    access_token: str | None,
    session: AsyncSession
) -> dict[str, str]:
    """
    Mengakhiri sesi pengguna.

    Proses:
    1. Menyimpan token ke tabel BlacklistToken agar tidak bisa dipakai lagi.
    2. Menghapus cookie "access_token_inventory" dari browser.

    Args:
        response (Response): Response FastAPI untuk menghapus cookie.
        get_token (Logout): Berisi token JWT yang sedang dipakai.
        session (AsyncSession): Sesi database async.

    Returns:
        dict[str, str]: Pesan konfirmasi logout.
    """

    # Simpan token ke blacklist hanya jika token tersedia
    tokens_to_blacklist = [t for t in (refresh_token, access_token) if t]
    
    for tok in tokens_to_blacklist:
        try:
            jwt.decode(jwt=tok, key=settings.secret_key, algorithms=[settings.algorithm])
        except jwt.PyJWTError:
            continue
        if await session.get(BlacklistToken, tok) is None:
            try:
                await save_db(session, BlacklistToken(token=tok))
            except ConflictError:
                pass   # logout ganda bersamaan: token sudah masuk blacklist

    # Hapus cookie
    for key in ["access_token_inventory", "refresh_token_inventory"]:
        response.delete_cookie(
            key=key,
            httponly=True,
            samesite="lax",
            secure=settings.https,
            domain=settings.domain,
            path="/"
        )

    return {"status": "success", "message": "Berhasil logout"}


async def edit_status(
    user_target: EditStatus,
    session: AsyncSession,
    actor: Auth
) -> dict[str, str]:
    """
    (Admin) Mengubah status kerja dan/atau peran akun pengguna lain.

    Pengaman:
    - Admin tidak boleh mengubah akunnya sendiri.
    - Harus tersisa minimal satu admin aktif dan terverifikasi.
    - Semua sesi akun target dicabut (token_version naik).
    """

    user_to_edit = await session.get(Auth, user_target.user_id)
    if user_to_edit is None:
        raise HTTPException(status_code=404, detail="User target tidak ditemukan")

    data = user_target.model_dump(exclude_unset=True, exclude_none=True)
    data.pop("user_id", None)
    if not data:
        raise HTTPException(status_code=400, detail="Isi status atau role yang ingin diubah")

    if user_to_edit.id == actor.id:
        raise HTTPException(status_code=400, detail="Anda tidak boleh mengubah status/peran akun Anda sendiri.")

    kehilangan_admin = user_to_edit.role == Role.ADMIN and (
        data.get("role", user_to_edit.role) != Role.ADMIN
        or data.get("status", user_to_edit.status) != Status.AKTIF
    )
    if kehilangan_admin:
        sisa = (await session.exec(
            select(func.count()).select_from(Auth).where(
                col(Auth.role) == Role.ADMIN,
                col(Auth.status) == Status.AKTIF,
                col(Auth.is_verified).is_(True),
                col(Auth.id) != user_to_edit.id,
            )
        )).one()
        if sisa == 0:
            raise HTTPException(status_code=400, detail="Harus tersisa minimal satu admin aktif.")

    sebelum = {k: getattr(user_to_edit, k) for k in data}
    user_to_edit.sqlmodel_update(data)
    user_to_edit.token_version += 1
    user_to_edit.riwayat_status_kerja = datetime.now(timezone.utc)
    catat(session, actor.id, "akun.ubah_status", "auth", user_to_edit.id,
          {"email": user_to_edit.email, "sebelum": sebelum, "sesudah": data})

    await save_db(session, user_to_edit)
    return {"message": "Status akun berhasil diperbarui"}


async def change_password(
    data: ChangePassword,
    user: Auth,
    response: Response,
    session: AsyncSession
) -> dict[str, str]:
    """
    Mengganti password sendiri. Semua sesi lama dicabut (token_version naik);
    cookie baru langsung dipasang untuk perangkat yang sedang dipakai.
    """

    if not await verify_password_async(data.current_password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Password saat ini salah")
    if data.current_password == data.new_password:
        raise HTTPException(status_code=400, detail="Password baru harus berbeda dari yang lama")

    user.hashed_password = await hash_password_async(data.new_password)
    user.token_version += 1
    catat(session, user.id, "akun.ganti_password", "auth", user.id)
    await save_db(session, user)

    return await token(
        user_id=user.id,
        durasi=settings.not_remember_token_expire,
        response=response,
        session=session,
    )


async def purge_blacklist(session: AsyncSession) -> int:
    """
    Menghapus entri blacklist yang pasti sudah kedaluwarsa (lebih tua dari masa berlaku
    token terpanjang + 1 hari). Aman: token yang sudah kedaluwarsa ditolak oleh pemeriksaan
    `exp` JWT, jadi tidak perlu lagi dicatat di blacklist.

    Returns:
        int: Jumlah baris yang dihapus.
    """
    batas = datetime.now(timezone.utc) - timedelta(
        days=max(settings.remember_token_expire, settings.not_remember_token_expire) + 1
    )
    hasil = await session.exec(delete(BlacklistToken).where(col(BlacklistToken.blacklisted_at) < batas))  # type: ignore[call-overload]
    await session.commit()
    return hasil.rowcount or 0
