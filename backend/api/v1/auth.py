"""
Module:
    api/v1/auth.py
Deskripsi:
    Endpoint HTTP untuk autentikasi dan manajemen akun. Lapisan ini hanya
    menerima request dan memeriksa login lewat dependency, lalu meneruskan
    pekerjaan ke services/auth.py.

Endpoints (prefix /thorix-api/v1/auth):
    GET    /me                - Data pengguna yang sedang login.
    POST   /sign-up           - Daftar akun baru (menunggu persetujuan admin).
    POST   /sign-in           - Masuk; token JWT disimpan di cookie HttpOnly.
    DELETE /sign-out           - Keluar; token dimasukkan ke blacklist.
    PATCH  /edit-profile      - Ubah nama dan/atau email sendiri.
    POST   /show-not-verified - (Admin) Daftar akun yang belum diverifikasi.
    POST   /verify-email      - (Admin) Verifikasi akun berdasarkan email.
    PATCH  /edit-status       - (Admin) Ubah status kerja akun pengguna lain.
"""

from typing import Sequence, cast

from slowapi.util import get_remote_address
from fastapi import APIRouter, Depends, Response, Request, Query, Cookie
from sqlmodel.ext.asyncio.session import AsyncSession

from ...core.security import (get_refresh_user,
                              get_access_user,
                              CookieRefreshToken)
from ...core.limiter import (limit, LIMIT_PROFILE,
                             LIMIT_SIGNUP, LIMIT_LOGIN,
                             LIMIT_READ, LIMIT_WRITE)
from ...core.enums import FilterAkun, Role
from ...db.sessions import get_session
from ...models.auth import Auth
from ...schemas.auth import (ShowMe, UserAdminRead, SignIn,
                             SignUp, EditProfile,
                             VerifyEmail, EditStatus, ChangePassword)
from ...services.auth import edit_auth as ea
from ...services.auth import sign_out_account as soa
from ...services.auth import sign_in as si
from ...services.auth import sign_up as up
from ...services.auth import verify_email as ve
from ...services.auth import edit_status as es
from ...services.auth import show_user as su
from ...services.auth import refresh_token as rt
from ...services.auth import change_password as cp


router = APIRouter(prefix="/auth", tags=["Auth"])


@router.get("/me", response_model=ShowMe)
@limit(LIMIT_READ)
async def get_me(
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: Auth = Depends(get_access_user()),
) -> Auth:
    """
    Mengambil data pengguna yang sedang login.

    Args:
        user (Auth): Objek pengguna yang sedang login, diperoleh dari dependency get_access_user().
    """
    return cast(Auth, await session.get(Auth, user.id))


@router.get("/show", response_model=Sequence[UserAdminRead])
@limit(LIMIT_READ)
async def show_accounts(
    request: Request,
    data: FilterAkun = Query("unverified", description="unverified | all | aktif | resign | phk | pensiun"),
    jumlah: int = Query(50, ge=1, le=200, alias="limit", description="Jumlah baris per halaman"),
    page: int = Query(1, ge=1, description="Nomor halaman"),
    session: AsyncSession = Depends(get_session),
    user: Auth = Depends(get_access_user(allowed_roles=[Role.ADMIN])),
) -> Sequence[Auth]:
    """
    (Admin) Menampilkan akun pengguna berdasarkan filter status/verifikasi.
    Default (data=True) menampilkan akun yang belum diverifikasi.
    """
    return await su(session, data, jumlah, page)


@router.post("/sign-up")
@limit(LIMIT_SIGNUP)
async def sign_up(
    request: Request,
    data_in: SignUp,
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """
    Mendaftarkan akun baru dengan peran staff.

    Akun baru belum terverifikasi dan masuk antrean; admin harus memverifikasinya
    lewat POST /auth/verify-email sebelum akun itu bisa masuk.

    Args:
        data_in (SignUp): name, email, dan password. Password minimal 8 karakter
            dan mengandung huruf besar, huruf kecil, angka, serta simbol.

    Returns:
        dict[str, str]: Pesan sukses pendaftaran.

    Raises:
        HTTPException: 400 jika email sudah terdaftar atau masih dalam antrean.
    """
    return await up(data_in, session)


@router.post("/sign-in")
@limit(LIMIT_LOGIN)
async def sign_in(
    request: Request,
    response: Response,
    signin: SignIn,
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """
    Masuk dengan email dan password.

    Jika berhasil, server menyimpan JWT di cookie HttpOnly "access_token_inventory".
    Frontend tidak perlu menyimpan token sendiri; browser mengirim cookie itu otomatis.

    Args:
        response (Response): Dipakai server untuk memasang cookie.
        signin (SignIn): email, password, dan remember (True = sesi lebih lama).
            Catatan: ini adalah body JSON, bukan objek Request milik FastAPI.

    Returns:
        dict[str, str]: Pesan "Login berhasil".

    Raises:
        HTTPException: 401 jika email atau password salah.
            403 jika akun belum diverifikasi atau statusnya tidak aktif.
    """
    return await si(response, signin, session, get_remote_address(request))


@router.post("/verify-email")
@limit(LIMIT_WRITE)
async def verify_email(
    request: Request,
    data: VerifyEmail,
    session: AsyncSession = Depends(get_session),
    user: Auth = Depends(get_access_user(allowed_roles=[Role.ADMIN]))
) -> dict[str, str]:
    """
    (Admin) Memverifikasi akun pendaftar berdasarkan email.

    Args:
        data (VerifyEmail): Email akun yang akan diverifikasi.

    Returns:
        dict[str, str]: Pesan sukses.

    Raises:
        HTTPException: 403 jika pemanggil bukan admin; 404 jika email tidak ditemukan.
    """
    return await ve(data, session, user)


@router.delete("/sign-out")
@limit(LIMIT_LOGIN)
async def sign_out(
    request: Request,
    response: Response,
    refresh_token_inventory: str | None = Cookie(None),
    access_token_inventory: str | None = Cookie(None), 
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """
    Mengakhiri sesi pengguna (logout).

    Token yang sedang dipakai dimasukkan ke blacklist sehingga tidak bisa dipakai
    lagi walau belum kedaluwarsa, lalu cookie "access_token_inventory" dihapus dari browser.

    Returns:
        dict[str, str]: Pesan konfirmasi logout.

    Raises:
        HTTPException: 401 jika belum login atau token sudah tidak berlaku.
    """
    return await soa(
        response,
        refresh_token_inventory,
        access_token_inventory,
        session
        )


@router.post("/refresh_token")
@limit(LIMIT_LOGIN)
async def refresh(
    request: Request,
    response: Response,
    get_refresh_token: CookieRefreshToken = Depends(get_refresh_user()),
    session: AsyncSession = Depends(get_session)
) -> None:
    """Menerbitkan access token baru (cookie) dari refresh token yang masih berlaku."""
    await rt(response, get_refresh_token, session)


@router.patch("/edit-profile")
@limit(LIMIT_PROFILE)
async def edit_profile(
    request: Request,
    edit_in: EditProfile,
    user: Auth = Depends(get_access_user()),
    session: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    """
    Mengubah nama dan/atau email milik pengguna yang sedang login.

    Hanya field yang dikirim yang diubah; field yang tidak dikirim dibiarkan.

    Args:
        edit_in (EditProfile): name dan/atau email baru (keduanya opsional).

    Returns:
        None: Respons berisi null jika berhasil.

    Raises:
        HTTPException: 401 jika belum login.
    """
    return await ea(edit_in, session, user)


@router.patch("/edit-status")
@limit(LIMIT_PROFILE)
async def edit_status(
    request: Request,
    user_target: EditStatus,
    user: Auth = Depends(get_access_user(allowed_roles=[Role.ADMIN])),
    session: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    """
    (Admin) Mengubah status kerja akun pengguna lain.

    Args:
        user_target (EditStatus): user_id akun yang diubah dan status barunya
            (aktif, resign, phk, atau pensiun).

    Returns:
        dict[str, str]: Pesan konfirmasi.

    Raises:
        HTTPException: 403 jika pemanggil bukan admin; 404 jika user target tidak ada.
    """
    return await es(user_target, session, user)


@router.post("/change-password")
@limit(LIMIT_PROFILE)
async def change_password(
    request: Request,
    response: Response,
    data: ChangePassword,
    user: Auth = Depends(get_access_user()),
    session: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    """Ganti password sendiri; semua sesi lama dicabut dan cookie baru dipasang."""
    return await cp(data, user, response, session)
