"""
Module:
    schemas/auth.py
Deskripsi:
    Mendefinisikan skema Pydantic (DTO - Data Transfer Object) untuk
    validasi dan serialisasi data request/response pada fitur autentikasi.
    Skema ini digunakan sebagai kontrak data antara client dan API.
"""

import uuid
import re
from typing import Annotated

from pydantic import BaseModel, EmailStr, AfterValidator, BeforeValidator, Field, StringConstraints

from ..core.enums import Status, Role


def validate_password_strength(v: str) -> str:
    """
    Memeriksa kekuatan password saat pendaftaran.

    Aturan: minimal 8 karakter; mengandung huruf besar, huruf kecil, angka,
    dan satu simbol (karakter apa pun selain huruf dan angka).

    Args:
        v (str): Password yang diperiksa.

    Returns:
        str: Password yang sama jika lolos.

    Raises:
        ValueError: Berisi aturan yang dilanggar. Pydantic mengubahnya menjadi
            respons 422 dengan pesan "Value error, <pesan>".
    """

    if len(v) < 8:
        raise ValueError("Password minimal harus 8 karakter.")
    if len(v.encode("utf-8")) > 72:   # batas keras bcrypt; bcrypt>=5 melempar ValueError di atasnya
        raise ValueError("Password terlalu panjang (maksimal 72 byte; karakter non-ASCII memakan >1 byte).")
    if not re.search(r"[A-Z]", v):
        raise ValueError("Password harus mengandung setidaknya satu huruf besar.")
    if not re.search(r"[a-z]", v):
        raise ValueError("Password harus mengandung setidaknya satu huruf kecil.")
    if not re.search(r"\d", v):
        raise ValueError("Password harus mengandung setidaknya satu angka.")
    if not re.search(r"[^A-Za-z0-9]", v):
        raise ValueError("Password harus mengandung setidaknya satu simbol khusus.")
    return v

def _normalisasi_email(v: object) -> object:
    """Buang spasi di tepi dan ubah ke huruf kecil sebelum divalidasi sebagai email."""
    return v.strip().lower() if isinstance(v, str) else v

EmailNormal = Annotated[EmailStr, BeforeValidator(_normalisasi_email)]
NamaOrang = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

class SignUp(BaseModel):
    """
    Body request pendaftaran akun baru.

    Attributes:
        name (str): Nama lengkap.
        email (EmailStr): Alamat email (format divalidasi otomatis).
        password (str): Password; harus lolos validate_password_strength.
    """

    name: NamaOrang
    email: EmailNormal
    password: Annotated[
        str, 
        AfterValidator(validate_password_strength)
    ]
        

class SignIn(BaseModel):
    """
    Body request login.

    Attributes:
        email (EmailStr): Alamat email akun.
        password (str): Password asli (plaintext); dibandingkan dengan hash di database.
        remember (bool): True = sesi lebih lama ("ingat saya"). Bawaan False.
    """

    email: EmailNormal
    password: str = Field(max_length=128)
    remember: bool = False


class EditProfile(BaseModel):
    """
    Body request ubah profil. Hanya field yang dikirim yang diubah.

    Attributes:
        email (EmailStr | None): Email baru, atau None untuk tidak mengubah.
        name (str | None): Nama baru, atau None untuk tidak mengubah.
    """

    email: EmailNormal | None = None
    name: NamaOrang | None = None


class ChangePassword(BaseModel):
    """Body ganti password: password lama wajib dikirim ulang."""

    current_password: str = Field(max_length=128)
    new_password: Annotated[str, AfterValidator(validate_password_strength)]


class ShowMe(BaseModel):
    """
    Respons data profil pengguna yang sedang login (GET /auth/me).

    Attributes:
        id (uuid.UUID): ID unik pengguna.
        email (EmailStr): Alamat email.
        name (str): Nama pengguna.
        role (str): Peran pengguna (admin/staff).
    """

    id: uuid.UUID
    email: EmailNormal
    name: str
    role: str


class UserAdminRead(BaseModel):
    """Baris daftar akun untuk admin (GET /auth/show): termasuk status & verifikasi."""

    id: uuid.UUID
    email: EmailNormal
    name: str
    role: str
    status: str
    is_verified: bool


class VerifyEmail(BaseModel):
    """
    Body request verifikasi akun oleh admin.

    Attributes:
        email (EmailStr): Email akun yang akan diverifikasi.
        is_verified (bool): Saat ini tidak berpengaruh; service selalu mengisi True.
    """

    email: EmailNormal
    is_verified: bool


class EditStatus(BaseModel):
    """
    Body request ubah status kerja akun (khusus admin).

    Attributes:
        user_id (uuid.UUID): ID akun yang diubah.
        status (Status): Status baru: aktif, resign, phk, atau pensiun.
    """

    user_id: uuid.UUID
    status: Status | None = None
    role: Role | None = None


class CookieRefreshToken(BaseModel):
    """
    Isi (payload) JWT refresh token yang disimpan di cookie.

    Attributes:
        sub (str): ID pengguna (UUID dalam bentuk string); acuan utama identitas.
        role (Role): Peran pengguna; acuan otorisasi di endpoint lain.
        type (str): Jenis token; harus "refresh" untuk refresh token.
    """ 

    sub: uuid.UUID
    type: str
    ver: int


class CookieToken(CookieRefreshToken):
    """
    Isi (payload) JWT login yang disimpan di cookie.

    Attributes:
        sub (str): ID pengguna (UUID dalam bentuk string); acuan utama identitas.
        email (EmailStr): Email pengguna saat token dibuat.
        name (str): Nama pengguna saat token dibuat.
        type (str): Jenis token; harus "access" untuk login biasa.
    """

    role: Role


class Token(CookieToken):
    """
    Isi (payload) JWT login yang disimpan di cookie.

    Attributes:
        sub (str): ID pengguna (UUID dalam bentuk string); acuan utama identitas.
        email (EmailStr): Email pengguna saat token dibuat.
        name (str): Nama pengguna saat token dibuat.
        type (str): Jenis token; harus "access" untuk login biasa.
    """


class Logout(BaseModel):
    """
    Skema untuk request logout pengguna.

    Attributes:
        token (str): JWT access token yang akan di-blacklist.
    """
    token: str