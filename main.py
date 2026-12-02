"""
main.py — Entry point aplikasi Thorix API (Inventory Multi-Role System).

Merakit aplikasi FastAPI: siklus hidup startup/shutdown (menyiapkan tabel dan
akun admin pertama), CORS, file statis, router backend/frontend, serta
exception handler global yang membalas JSON untuk rute API dan halaman HTML
untuk rute lainnya.

Jalankan dari root proyek:  python main.py
"""

from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Awaitable, Callable

import asyncio
import logging
from urllib.parse import quote

import uvicorn
from fastapi import APIRouter, FastAPI, Request, status, Response
from sqlalchemy import text
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.encoders import jsonable_encoder
from slowapi.errors import RateLimitExceeded

from backend.routers import backend_router
from backend.core.config import settings
from backend.core.limiter import limiter
from backend.core.errors import ConflictError
from backend.db import sessions, seed
from backend.services.auth import purge_blacklist
from frontend.routers import frontend_router, templates

debug_router: APIRouter | None = None
try:
    from debug_errors import debug_router
except ImportError:
    pass

# =============================================================================
# 1. KONFIGURASI DASAR
# =============================================================================
RESET = "\033[0m"
HIJAU = "\033[92m"
KUNING = "\033[93m"
CYAN = "\033[96m"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("thorix")

SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}

APP_VERSION = "1.1.0"
APP_TITLE = settings.project_name


# Path direktori proyek & folder static frontend
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "frontend" / "static"


@asynccontextmanager
async def lifespan(life_app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Konteks manajer lifecycle aplikasi FastAPI.

    Dijalankan saat startup:
        - Mencetak nama aplikasi yang sedang berjalan.
        - Menginisialisasi database (membuat tabel jika belum ada).

    Dijalankan saat shutdown:
        - Mencetak pesan bahwa aplikasi sedang dimatikan.

    Args:
        life_app (FastAPI): Instance aplikasi FastAPI yang sedang berjalan.
    """
    # --- STARTUP ---
    print(f"{CYAN}INFO{RESET}:\t Aplikasi {life_app.title} sedang berjalan...")
    if not settings.https:
            print(f"{KUNING}PERINGATAN{RESET}:\t HTTPS=false, cookie login TIDAK memakai flag Secure. "
                  "Jangan dipakai di internet; set HTTPS=true di balik HTTPS.")
    
    # ==========================================
    # LOGIKA STARTUP (dieksekusi saat server boot)
    # ==========================================
    print(f"{CYAN}INFO{RESET}:\t Memulai pemeriksaan database...")
    await sessions.create_engine()
    print(f"{CYAN}INFO{RESET}:\t Database siap digunakan.")

    await seed.check_database_is_empty()

    async def _bersihkan_blacklist() -> None:
        """Hapus token blacklist yang pasti sudah kedaluwarsa, tiap jam (tabel tidak membengkak)."""
        while True:
            try:
                async with sessions.async_session_factory() as s:
                    await purge_blacklist(s)
            except Exception:
                logger.exception("Gagal membersihkan blacklist token")
            await asyncio.sleep(3600)

    purge_task = asyncio.create_task(_bersihkan_blacklist())

    # Menyerahkan kontrol ke aplikasi FastAPI
    yield

    purge_task.cancel()

    # ==========================================
    # LOGIKA SHUTDOWN (dieksekusi saat server mati)
    # ==========================================
    print("Menutup koneksi pool database...")
    # Tutup semua pool koneksi asyncpg agar tidak ada connection leak
    await sessions.close_engine()
    print("Koneksi database berhasil ditutup.")

# =============================================================================
# 3. INISIALISASI APLIKASI FASTAPI DAN SLOWAPI
# =============================================================================

# PENTING: root_path harus sinkron dengan konfigurasi reverse proxy Nginx
# /docs, /redoc, dan /openapi.json hanya aktif saat DEBUG=true (membocorkan peta endpoint)
app = FastAPI(
    title=APP_TITLE,
    lifespan=lifespan,
    root_path=settings.root_path,
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None
)

app.state.limiter = limiter


# =============================================================================
# 4. MIDDLEWARE
# =============================================================================

class BodySizeLimitMiddleware:
    """Tolak body yang Content-Length-nya melebihi batas dengan 413, sebelum diproses sama sekali."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            for nama, nilai in scope["headers"]:
                if nama == b"content-length":
                    try:
                        ukuran = int(nilai)
                    except ValueError:
                        ukuran = self.max_bytes + 1
                    if ukuran > self.max_bytes:
                        resp = JSONResponse(
                            {"detail": "Isi permintaan terlalu besar."},
                            status_code=413,
                            headers=SECURITY_HEADERS,
                        )
                        await resp(scope, receive, send)
                        return
        await self.app(scope, receive, send)


@app.middleware("http")
async def security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Menambahkan header keamanan standar ke setiap respons."""
    response = await call_next(request)
    response.headers.setdefault("X-Frame-Options", "DENY")              # cegah clickjacking
    response.headers.setdefault("X-Content-Type-Options", "nosniff")    # cegah MIME sniffing
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if settings.https:
        # HSTS hanya dikirim bila HTTPS aktif (1 tahun)
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Accept", "Authorization"],
)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)


# =============================================================================
# 5. STATIC FILES
# =============================================================================

app.mount(
    "/thorix-static",
    StaticFiles(directory=str(STATIC_DIR)),
    name="static",
)


# =============================================================================
# 6. ROUTES
# =============================================================================

@app.get(
    "/thorix-api/health",
    tags=["Status Sistem"],
    summary="Cek Status Server",
)
async def health_check() -> dict[str, str]:
    """
    Endpoint sederhana untuk mengecek ketersediaan server Thorix API.
    """
    return {"status": "online", "app": APP_TITLE, "version": APP_VERSION}


@app.get(
    "/thorix-api/ready",
    tags=["Status Sistem"],
    summary="Cek Kesiapan (termasuk database)",
)
async def readiness_check() -> JSONResponse:
    """Memastikan database benar-benar bisa dijawab; dipakai load balancer/monitoring."""
    try:
        async with sessions.async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Readiness check gagal")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "database tidak tersedia"},
            headers=SECURITY_HEADERS,
        )
    return JSONResponse({"status": "ready"})

if debug_router is not None:
    app.include_router(debug_router)
app.include_router(backend_router)
app.include_router(frontend_router)


# =============================================================================
# 7. EXCEPTION HANDLERS
# =============================================================================
 
# Peta kode status HTTP -> halaman HTML khusus di html/exceptions/.
# Kode yang TIDAK ada di peta ini (mis. 400, 402, 409, dll.) akan jatuh
# ke template umum "/html/exceptions/error.html".
STATUS_TEMPLATE_MAP = {
    status.HTTP_400_BAD_REQUEST: "/html/exceptions/400.html",
    status.HTTP_403_FORBIDDEN: "/html/exceptions/403.html",
    status.HTTP_404_NOT_FOUND: "/html/exceptions/404.html",
    status.HTTP_405_METHOD_NOT_ALLOWED: "/html/exceptions/405.html",
    status.HTTP_422_UNPROCESSABLE_CONTENT: "/html/exceptions/422.html",
    status.HTTP_429_TOO_MANY_REQUESTS: "/html/exceptions/429.html",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "/html/exceptions/500.html",
    status.HTTP_502_BAD_GATEWAY: "/html/exceptions/502.html",
    status.HTTP_503_SERVICE_UNAVAILABLE: "/html/exceptions/503.html",
    status.HTTP_504_GATEWAY_TIMEOUT: "/html/exceptions/504.html",
}
 
# Pesan default per kode status, dipakai kalau exc.detail kosong/generik.
DEFAULT_DETAIL_MAP = {
    status.HTTP_400_BAD_REQUEST: "Permintaan yang dikirim tidak valid.",
    status.HTTP_403_FORBIDDEN: "Anda tidak memiliki izin untuk mengakses halaman ini.",
    status.HTTP_404_NOT_FOUND: "Halaman atau data yang dicari tidak ditemukan.",
    status.HTTP_405_METHOD_NOT_ALLOWED: "Metode permintaan tidak diizinkan untuk rute ini.",
    status.HTTP_422_UNPROCESSABLE_CONTENT: "Data yang dikirim tidak lolos validasi.",
    status.HTTP_429_TOO_MANY_REQUESTS: "Terlalu banyak permintaan, silakan coba lagi nanti.",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "Terjadi kesalahan internal pada server.",
    status.HTTP_502_BAD_GATEWAY: "Server menerima balasan tidak valid dari layanan lain.",
    status.HTTP_503_SERVICE_UNAVAILABLE: "Layanan sedang tidak tersedia, silakan coba lagi nanti.",
    status.HTTP_504_GATEWAY_TIMEOUT: "Server tidak menerima balasan tepat waktu.",
}

def _is_api_route(request: Request) -> bool:
    """Deteksi apakah permintaan berasal dari klien API (bukan browser HTML)."""
    return (
        request.url.path.startswith("/thorix-api/")
        or "application/json" in request.headers.get("accept", "")
    )
 
 
def _render_error_page(
    request: Request,
    status_code: int,
    detail: str | None,
    path: str | None = None,
) -> Response:
    """Render halaman HTML sesuai kode status, jatuh ke error.html kalau tak dipetakan."""
    template_name = STATUS_TEMPLATE_MAP.get(status_code, "/html/exceptions/error.html")
    context: dict[str, Any] = {
        "status_code": status_code,
        "detail": detail or DEFAULT_DETAIL_MAP.get(status_code),
    }
    if path is not None:
        context["path"] = path
 
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
        status_code=status_code,
    )


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Membalas 429 dengan format sama seperti error lain ({"detail": ...}) plus Retry-After."""
    detik = exc.limit.limit.get_expiry() if exc.limit is not None else 60

    return JSONResponse(
        status_code=429,
        content={"detail": "Terlalu banyak permintaan. Coba lagi sebentar."},
        headers={"Retry-After": str(detik)},
    )

 
@app.exception_handler(ConflictError)
async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
    """Pelanggaran unique/FK dari database -> 409, bukan 500."""
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": exc.detail})


@app.exception_handler(StarletteHTTPException)
async def custom_http_exception_handler(
    request: Request,
    exc: StarletteHTTPException
) -> Response:
    """Handler terpusat untuk semua HTTPException (400, 401, 403, 404, dll)."""
 
    is_api_route = _is_api_route(request)
 
    # 1. Tangani 401 Unauthorized (Sesi Habis/Belum Login) — kasus khusus,
    #    diarahkan (redirect) ke halaman login, bukan ditampilkan sebagai halaman error.
    if exc.status_code == status.HTTP_401_UNAUTHORIZED:
        if is_api_route:
            return JSONResponse(
                content={"detail": exc.detail or "Sesi Anda telah kedaluwarsa"},
                status_code=401,
            )
 
        # Simpan halaman asal agar bisa diredirect kembali setelah login
        redirect_url = f"{settings.root_path}/?expired=true&next={quote(request.url.path, safe='/')}"
        return RedirectResponse(
            url=redirect_url,
            status_code=status.HTTP_303_SEE_OTHER,
        )
 
    # 2. Rute API -> selalu balas JSON, bukan halaman HTML.
    if is_api_route:
        return JSONResponse(
            content={"detail": exc.detail or DEFAULT_DETAIL_MAP.get(exc.status_code, "Terjadi kesalahan")},
            status_code=exc.status_code,
            headers=exc.headers,   # mis. Retry-After pada 429
        )
 
    # 3. Rute halaman (browser) -> render template HTML sesuai kode status.
    #    400, 403, 404, 405, 422, 429, 500, 502, 503, 504 punya halaman
    #    masing-masing; kode lain otomatis jatuh ke error.html.
    path = request.url.path if exc.status_code in (status.HTTP_400_BAD_REQUEST, status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND) else None
    return _render_error_page(request, exc.status_code, exc.detail, path=path)
 

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> Response:
    """
    Handler untuk 422 Unprocessable Entity yang dilempar FastAPI saat
    body/query/path parameter gagal validasi Pydantic (bukan HTTPException).
    """
    is_api_route = _is_api_route(request)

    if is_api_route:
        return JSONResponse(
            content={
                "detail": "Data yang dikirim tidak valid.",
                "errors": jsonable_encoder(exc.errors()),
            },
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    return _render_error_page(
        request,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "Data yang dikirim tidak lolos validasi. Periksa kembali isian Anda.",
    )

 
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> Response:
    """
    Menangkap error tak terduga (bukan HTTPException) agar tidak
    membocorkan stack trace mentah ke client dan tetap konsisten
    dengan format response API/HTML di atas.
    """
    logger.error("Unhandled error %s %s", request.method, request.url.path, exc_info=exc)
 
    if _is_api_route(request):
        return JSONResponse(
            content={"detail": "Terjadi kesalahan internal pada server"},
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            headers=SECURITY_HEADERS,   # handler ini dijalankan di luar middleware, jadi header harus dipasang manual
        )
 
    return _render_error_page(
        request,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "Terjadi kesalahan internal pada server",
    )
 

# =============================================================================
# 8. ENTRY POINT
# =============================================================================

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=settings.host,                              # bawaan 127.0.0.1; 0.0.0.0 hanya bila memang perlu
        port=settings.port,
        reload=settings.debug,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,  # hanya percayai X-Forwarded-For dari proxy ini
    )