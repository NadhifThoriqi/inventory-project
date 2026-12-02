"""
Module:
    core/config.py
Deskripsi:
    Membaca konfigurasi aplikasi dari environment dan file .env, lalu
    menyediakannya sebagai satu objek `settings` yang dipakai seluruh aplikasi.
    Prioritas nilai: variabel environment sistem > file .env > nilai default.
Author:
    Nadhif Thoriqi
"""

from starlette.config import Config
from pydantic import EmailStr, TypeAdapter

config = Config(".env")


def _csv(value: str) -> list[str]:
    """Ubah 'a,b,c' menjadi ['a', 'b', 'c'] (cast=list[str] bawaan memecah per KARAKTER)."""
    return [item.strip() for item in value.split(",") if item.strip()]

# Batas minimum panjang SECRET_KEY (karakter) dan daftar algoritma JWT yang diizinkan
MIN_SECRET_KEY_LENGTH = 32
ALLOWED_ALGORITHMS = {"HS256", "HS384", "HS512"}

# Nilai contoh dari .env.example yang TIDAK boleh dipakai sungguhan
PLACEHOLDER_VALUES = {"Ganti-Password-Ini-123!", "ganti-dengan-string-acak-yang-panjang"}


class AppConfig:
    """
    Kumpulan pengaturan aplikasi yang dibaca dari .env.

    Attributes:
        database_url (str): URL database async (WAJIB), mis. postgresql+asyncpg://...
        secret_key (str): Kunci penanda tangan JWT (WAJIB).
        project_name (str): Judul aplikasi di Swagger dan /health.
        port (int): Port server dan acuan origin CORS.
        debug (bool): True = cetak query SQL dan aktifkan reload server.
        algorithm (str): Algoritma JWT, bawaan HS256.
        not_remember_token_expire (int): Masa berlaku token biasa, dalam 1 HARI.
        remember_token_expire (int): Masa berlaku token "ingat saya", dalam 30 HARI.
        cookie_secure (bool): Belum dipakai kode (yang dipakai: `https`).
        https (bool): True = cookie login diberi flag Secure.
        domain (str | None): Domain cookie login; None = domain asal.
        name (str): Nama admin pertama (WAJIB).
        email (EmailStr): Email admin pertama (WAJIB, divalidasi formatnya).
        password (str): Password admin pertama (WAJIB).
    """


    def __init__(self) -> None:
        """
        Membaca dan memvalidasi semua pengaturan.

        Raises:
            RuntimeError: Jika DATABASE_URL atau SECRET_KEY tidak ada atau kosong.
            KeyError: Jika variabel admin pertama (YOURNAME, EMAIL, PASSWORD) tidak ada.
        """
        # 1. Parsing variabel wajib (tanpa default)
        try:
            self.database_url: str = config("DATABASE_URL", cast=str)
            self.secret_key: str = config("SECRET_KEY", cast=str)
        except KeyError as e:
            # Menangkap variabel yang lupa ditulis sama sekali di .env
            raise RuntimeError(f"Konfigurasi wajib tidak ditemukan di .env: {e}") from e

        # 2. Parsing variabel opsional (dengan nilai default yang benar)
        self.project_name: str = config("PROJECT_NAME", cast=str, default="FastAPI App")
        self.port: int = config("PORT", cast=int, default=8000)
        self.debug: bool = config("DEBUG", cast=bool, default=False)
        self.origins: list[str] = config("ALLOWED_ORIGINS", cast=_csv, default="")
        self.host: str = config("HOST", cast=str, default="127.0.0.1")
        self.forwarded_allow_ips: str = config("FORWARDED_ALLOW_IPS", cast=str, default="127.0.0.1")
        self.timezone: str = config("TIMEZONE", cast=str, default="Asia/Jakarta")
        self.root_path: str = config("ROOT_PATH", cast=str, default="/thorix")
        self.max_pending_signups: int = config("MAX_PENDING_SIGNUPS", cast=int, default=500)
        self.max_body_bytes: int = config("MAX_BODY_BYTES", cast=int, default=65536)

        # --- Auth / JWT ---
        self.algorithm: str = config("ALGORITHM", cast=str, default="HS256")
        self.not_remember_token_expire: int = config(
            "NOT_REMEMBER_TOKEN_EXPIRE", cast=int, default=1
        )
        self.remember_token_expire: int = config(
            "REMEMBER_TOKEN_EXPIRE", cast=int, default=30
        )
        
        # --- Network / Domain ---
        self.https: bool = config("HTTPS", cast=bool, default=False)
        self.domain: str | None = config("DOMAIN", default=None)

        # --- Admin Pertama ---
        # Kredensial admin pertama: hanya dibutuhkan saat tabel pengguna masih kosong (dicek di db/seed.py).
        # Setelah admin ada, ketiganya boleh dihapus dari .env.
        self.name: str = config("YOURNAME", cast=str, default="")
        self.email: str = config(
            "EMAIL",
            cast=lambda v: str(TypeAdapter(EmailStr).validate_python(v.strip().lower())) if v.strip() else "",
            default="",
        )
        self.password: str = config("PASSWORD", cast=str, default="")

        # 3. Validasi isi (mencegah variabel ada tapi nilainya kosong "")
        self._validate_not_empty()


    def _validate_not_empty(self) -> None:
        """Memastikan variabel krusial tidak berupa string kosong."""
        if not self.debug and not self.https:
            raise RuntimeError("CRITICAL: 'HTTPS' di .env harus True jika tidak dalam mode debug")
        
        if "*" in self.origins:
            raise RuntimeError("CRITICAL: ALLOWED_ORIGINS tidak boleh '*' karena cookie login dikirim (credentials).")

        if not self.secret_key.strip():
            raise RuntimeError("CRITICAL: 'SECRET_KEY' di .env tidak boleh kosong!")
        
        if not self.database_url.strip():
            raise RuntimeError("CRITICAL: 'DATABASE_URL' di .env tidak boleh kosong!")

        # SECRET_KEY: panjang minimal + bukan nilai contoh
        if len(self.secret_key) < MIN_SECRET_KEY_LENGTH or self.secret_key in PLACEHOLDER_VALUES:
            raise RuntimeError(
                f"CRITICAL: 'SECRET_KEY' minimal {MIN_SECRET_KEY_LENGTH} karakter dan bukan nilai contoh. "
                'Buat dengan: python -c "import secrets; print(secrets.token_urlsafe(64))"'
            )

        # ALGORITHM: hanya HMAC-SHA (daftar putih)
        if self.algorithm not in ALLOWED_ALGORITHMS:
            raise RuntimeError(
                f"CRITICAL: 'ALGORITHM' harus salah satu dari {sorted(ALLOWED_ALGORITHMS)}, bukan '{self.algorithm}'."
            )

        # PASSWORD admin pertama: harus kuat dan bukan nilai contoh
        from ..schemas.auth import validate_password_strength  # impor lokal, hindari impor melingkar

        if self.password:
            if self.password in PLACEHOLDER_VALUES:
                raise RuntimeError("CRITICAL: 'PASSWORD' admin masih nilai contoh dari .env.example, ganti dulu!")
            try:
                validate_password_strength(self.password)
            except ValueError as e:
                raise RuntimeError(f"CRITICAL: 'PASSWORD' admin lemah. {e}") from e

settings = AppConfig()