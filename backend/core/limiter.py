"""core/limiter.py — Satu-satunya tempat pengaturan batas laju (rate limit)."""

import time
from typing import Any, Callable, TypeVar

import jwt
from starlette.requests import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from .config import settings

# PENGHITUNG TUNGGAL (kunci = IP klien).
# Banyak worker? Limiter(key_func=get_remote_address, storage_uri="redis://localhost:6379")
def kunci_permintaan(request: Request) -> str:
    """
    Kunci batas laju: pengguna yang sudah login dihitung PER AKUN (token diverifikasi,
    jadi tak bisa dipalsukan); selain itu per alamat IP. Staf yang berbagi satu IP kantor
    tidak lagi saling menghabiskan kuota.
    """
    token = request.cookies.get("access_token_inventory")
    if not token:
        auth = request.headers.get("authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else None
    if token:
        try:
            sub = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm]).get("sub")
            if sub:
                return f"user:{sub}"
        except jwt.PyJWTError:
            pass
    return get_remote_address(request)


limiter = Limiter(key_func=kunci_permintaan)

# ANGKA BATAS, per IP
LIMIT_LOGIN = "20/minute"    # sign-in
LIMIT_SIGNUP = "5/minute"    # sign-up
LIMIT_PROFILE = "5/minute"   # edit-profile, edit-status
LIMIT_READ = "60/minute"     # GET dan pencarian
LIMIT_WRITE = "30/minute"    # tambah/ubah/hapus, transaksi, verifikasi

# PENJAGA LOGIN PER AKUN (email); disimpan di memori, per proses
MAX_GAGAL = 5
JENDELA_DETIK = 10 * 60
_gagal: dict[str, list[float]] = {}


def _kunci(email: str, ip: str) -> str:
    return f"{email.lower()}|{ip}"


def _terbaru(kunci: str) -> list[float]:
    sekarang = time.monotonic()
    daftar = [t for t in _gagal.get(kunci, []) if sekarang - t < JENDELA_DETIK]
    if daftar:
        _gagal[kunci] = daftar
    else:
        _gagal.pop(kunci, None)
    return daftar


MAX_KUNCI = 10_000   # batas memori: penyerang tak bisa menggelembungkan dict dengan email acak


def _sapu() -> None:
    sekarang = time.monotonic()
    for k in [k for k, v in _gagal.items() if not v or sekarang - v[-1] >= JENDELA_DETIK]:
        _gagal.pop(k, None)
    while len(_gagal) > MAX_KUNCI:
        _gagal.pop(next(iter(_gagal)))


def catat_gagal(email: str, ip: str) -> None:
    kunci = _kunci(email, ip)
    daftar = _terbaru(kunci)
    daftar.append(time.monotonic())
    _gagal[kunci] = daftar
    if len(_gagal) > MAX_KUNCI:
        _sapu()


def reset_gagal(email: str, ip: str) -> None:
    _gagal.pop(_kunci(email, ip), None)


def bersihkan_semua_gagal() -> None:
    """Kosongkan seluruh catatan login gagal (dipakai tes)."""
    _gagal.clear()


def sisa_waktu_kunci(email: str, ip: str) -> tuple[bool, int]:
    daftar = _terbaru(_kunci(email, ip))
    if len(daftar) < MAX_GAGAL:
        return False, 0
    sisa = int(JENDELA_DETIK - (time.monotonic() - daftar[0]))
    return True, max(sisa, 1)


F = TypeVar("F", bound=Callable[..., Any])


def limit(value: str) -> Callable[[F], F]:
    """
    Pembungkus bertipe untuk `limiter.limit`.

    slowapi tidak punya type hint, sehingga Pylance (mode strict) memberi peringatan
    pada setiap pemakaian dekoratornya. Peringatan itu ditekan SEKALI di sini; endpoint
    cukup memakai `@limit(LIMIT_...)` tanpa komentar apa pun.
    """
    return limiter.limit(value)  # type: ignore