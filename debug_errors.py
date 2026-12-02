"""
debug_errors.py — Router SEMENTARA untuk menguji semua exception_handler
dan halaman HTML di html/exceptions/ (400, 401, 403, 404, 405, 422, 429,
500, 502, 503, 504).

PENTING soal prefix:
    Router ini SENGAJA tidak diberi prefix "/thorix-api/", karena
    _is_api_route() di main.py mendeteksi "rute API" lewat cek
    `request.url.path.startswith("/thorix-api/")`. Kalau prefix debug
    ini ikut "/thorix-api/", semua requestnya otomatis dianggap API dan
    SELALU dibalas JSON — walau dibuka lewat browser. Makanya prefix-nya
    dibuat "/debug/..." (di luar "/thorix-api/") supaya jalur HTML-nya
    yang kepakai saat dibuka lewat browser biasa.

CARA PAKAI:
    1. Taruh file ini sejajar dengan main.py.
    2. Di main.py, tepat di atas "app.include_router(frontend_router)"
       tambahkan:

           from debug_errors import debug_router
           app.include_router(debug_router)

    3. Jalankan server, lalu buka tiap URL LANGSUNG DI BROWSER supaya
       tampil sebagai halaman HTML (bukan curl/Postman, karena kalau
       lewat curl tanpa header Accept, browser biasanya kirim
       "Accept: text/html" secara otomatis, sedangkan curl polos kirim
       "Accept: */*" — dua-duanya tetap lolos ke halaman HTML, asal
       tidak eksplisit minta "application/json"):

           http://localhost:2014/debug/error/400
           http://localhost:2014/debug/error/401
           http://localhost:2014/debug/error/403
           http://localhost:2014/debug/error/404
           http://localhost:2014/debug/error/405
           http://localhost:2014/debug/error/429
           http://localhost:2014/debug/error/500
           http://localhost:2014/debug/error/502
           http://localhost:2014/debug/error/503
           http://localhost:2014/debug/error/504

       Kalau justru ingin lihat balasan JSON versi API-nya (bukan
       halaman HTML), tinggal tambahkan header Accept saat request:
           curl http://localhost:2014/debug/error/404 \
                -H "Accept: application/json"

       Untuk 422, kirim body yang salah tipe:
           curl -X POST http://localhost:2014/debug/validate \
                -H "Content-Type: application/json" \
                -d '{"nama": "Budi", "umur": "bukan-angka"}'

       Untuk 500 versi "unhandled" (bukan HTTPException, menguji
       unhandled_exception_handler / catch-all Exception):
           http://localhost:2014/debug/crash

⚠️  HAPUS import & include_router(debug_router) ini sebelum deploy ke
    produksi — endpoint ini tidak untuk dipakai pengguna akhir.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

debug_router = APIRouter(prefix="/debug", tags=["Debug (hapus sebelum produksi)"])

# Pesan contoh per kode, biar gampang dibedakan saat lihat hasilnya
_CONTOH_PESAN = {
    400: "Contoh pesan 400 Bad Request (uji coba).",
    401: "Contoh pesan 401 Unauthorized (uji coba).",
    403: "Contoh pesan 403 Forbidden (uji coba).",
    404: "Contoh pesan 404 Not Found (uji coba).",
    405: "Contoh pesan 405 Method Not Allowed (uji coba).",
    429: "Contoh pesan 429 Too Many Requests (uji coba).",
    500: "Contoh pesan 500 Internal Server Error (uji coba).",
    502: "Contoh pesan 502 Bad Gateway (uji coba).",
    503: "Contoh pesan 503 Service Unavailable (uji coba).",
    504: "Contoh pesan 504 Gateway Timeout (uji coba).",
}


@debug_router.get("/error/{code}")
async def trigger_error(code: int):
    """
    Memicu HTTPException dengan kode status sesuai parameter `code`,
    supaya custom_http_exception_handler & halaman HTML-nya bisa dicek.
    Contoh: GET /debug/error/404
    """
    raise HTTPException(
        status_code=code,
        detail=_CONTOH_PESAN.get(code, f"Contoh pesan error {code} (uji coba)."),
    )


class ContohBody(BaseModel):
    """
    Body contoh untuk /debug/validate: sengaja dikirim tidak valid agar memicu
    error 422 sungguhan. Hanya untuk uji halaman error.

    Attributes:
        nama (str): Teks bebas.
        umur (int): Harus angka; mengirim teks memicu 422.
    """

    nama: str
    umur: int


@debug_router.post("/validate")
async def trigger_validation_error(payload: ContohBody) -> dict[str, bool | ContohBody]:
    """
    Memicu 422 SUNGGUHAN lewat validasi Pydantic (RequestValidationError),
    bukan HTTPException manual — untuk menguji validation_exception_handler.
    Kirim "umur" berupa teks (bukan angka) supaya validasi gagal.
    """
    return {"ok": True, "diterima": payload}


@debug_router.get("/crash")
async def trigger_unhandled_crash():
    """
    Melempar error Python biasa (bukan HTTPException), untuk menguji
    unhandled_exception_handler (catch-all Exception -> tampil sebagai 500).
    """
    raise RuntimeError("Simulasi error tak terduga (uji coba).")