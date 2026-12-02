# Inventory Multi-Role System (Thorix)

Aplikasi pencatatan stok barang (inventory) berbasis web dengan dua peran: **admin** dan **staff**.
Backend REST API dibuat dengan **FastAPI**, data disimpan di **PostgreSQL** lewat **SQLModel**
(async), dan login memakai **JWT** yang disimpan di cookie HttpOnly. Halaman depannya (login,
profil, dan halaman error) disajikan langsung oleh FastAPI memakai Jinja2.

## Dokumentasi & Pembaruan
* [Panduan Halaman & Tampilan Aplikasi](docs/pages.md)
* [Catatan Rilis (Changelog)](CHANGELOG.md)


## Fitur

| Bagian | Keterangan |
| --- | --- |
| Autentikasi | Daftar, masuk, keluar, lihat profil, ubah nama/email |
| Persetujuan akun | Pendaftar baru masuk antrean; **admin** memverifikasinya sebelum bisa masuk |
| Role | `admin`: kelola barang, verifikasi akun, ubah status akun. `staff`: lihat barang, catat transaksi |
| Barang (item) | Daftar dengan paginasi, detail, cari, tambah/ubah/hapus (admin). Stok awal barang baru selalu 0; stok hanya berubah lewat transaksi |
| Stok menipis | Barang dengan stok ≤ batas minimum (`min_stock`) ditampilkan lewat `/items/low-stock`, yang paling kekurangan lebih dulu |
| Transaksi stok | Catat barang masuk/keluar; stok diperbarui otomatis dan tidak boleh negatif |
| Admin pertama | Dibuat otomatis saat server pertama kali menyala, dari nilai di `.env` |
| Batas laju | Permintaan dibatasi per IP (balasan 429); angkanya diatur di satu tempat: `backend/core/limiter.py` |
| Halaman error | Halaman HTML untuk 400–504 (JSON untuk rute API) |

## Teknologi

- Python 3.12 (minimal 3.11, karena memakai `StrEnum`)
- FastAPI + Uvicorn
- SQLModel / SQLAlchemy async + asyncpg (PostgreSQL)
- PyJWT + bcrypt
- Jinja2 (template HTML)

## Struktur folder

```
inventory-project/
├── main.py                  # Entry point: app FastAPI, CORS, static, exception handler
├── debug_errors.py          # Rute uji halaman error (/debug/...) — hapus sebelum produksi
├── requirements.txt
├── .env.example             # Contoh konfigurasi (salin jadi .env)
├── backend/
│   ├── routers.py           # Router induk API (prefix /thorix-api)
│   ├── api/v1/              # Endpoint: auth, items, transactions
│   ├── services/            # Logika bisnis (dipanggil oleh endpoint)
│   ├── schemas/             # Model request/response (Pydantic)
│   ├── models/              # Tabel database (SQLModel)
│   ├── core/                # config (.env), security (JWT, bcrypt), enums
│   └── db/                  # Engine, session, helper simpan/ambil data, admin pertama
└── frontend/
    ├── routers.py           # Rute halaman HTML + mesin Jinja2
    ├── html/
    │   ├── index.html       # Halaman masuk / daftar / profil
    │   └── exceptions/      # Halaman error; semua mewarisi _base.html
    └── static/css/          # exceptions.css
```

Alur satu request API: `api/v1/*.py` (terima request) → `services/*.py` (logika) →
`models/*.py` (database), dengan `schemas/*.py` sebagai bentuk data masuk/keluar.

## Menjalankan di komputer sendiri

**Prasyarat:** Python 3.12 dan PostgreSQL yang sudah berjalan, dengan satu database kosong (mis. `inventory`).

```bash
# 1. Buat dan aktifkan virtual environment
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate

# 2. Pasang dependensi
pip install -r requirements.txt

# 3. Siapkan konfigurasi, lalu isi nilainya di .env
cp .env.example .env

# 4. Jalankan server (dari root proyek)
python main.py
```

Pada `.env`, yang **wajib** diisi: `DATABASE_URL`, `SECRET_KEY`, serta `YOURNAME`, `EMAIL`, `PASSWORD`
untuk akun admin pertama. Penjelasan tiap variabel ada di `.env.example`.

Tabel dibuat otomatis saat server pertama kali menyala (`create_all`), jadi belum perlu migrasi.
Port server mengikuti `PORT` di `.env` (bawaan **8000**).

| Apa | Alamat (dengan PORT bawaan) |
| --- | --- |
| Halaman login / profil | http://localhost:8000/ |
| Dokumentasi API (Swagger) | http://localhost:8000/docs |
| Cek server hidup | http://localhost:8000/thorix-api/health |

### Masuk pertama kali

1. Saat server menyala dan tabel pengguna masih kosong, akun admin dibuat dari `YOURNAME`,
   `EMAIL`, dan `PASSWORD` di `.env`. Masuklah dengan email dan password itu.
2. Staf mendaftar lewat halaman login. Akun mereka belum bisa masuk sampai admin
   memverifikasinya: lihat antrean di tab **Persetujuan** (atau `GET /auth/show?data=unverified`), lalu
   setujui lewat tombol **Setujui** (atau `POST /auth/verify-email`). Swagger `/docs` hanya aktif bila `DEBUG=true`.
3. Admin bisa mengganti password sendiri lewat `POST /auth/change-password`. Lakukan ini segera, lalu
   hapus baris `PASSWORD` dari `.env` (nilainya hanya dipakai sekali, saat admin pertama dibuat).

## Ringkasan endpoint

Semua endpoint berada di bawah `/thorix-api/v1`. Selain daftar dan masuk, endpoint butuh login
(cookie `access_token_inventory`, atau header `Authorization: Bearer <token>`).

### Auth

| Method | Path | Fungsi | Akses |
| --- | --- | --- | --- |
| POST | `/auth/sign-up` | Daftar akun baru (`name`, `email`, `password`) | Publik |
| POST | `/auth/sign-in` | Masuk (`email`, `password`, `remember` opsional) | Publik |
| GET | `/auth/me` | Data pengguna yang sedang login | Login |
| PATCH | `/auth/edit-profile` | Ubah `name` dan/atau `email` | Login |
| DELETE | `/auth/sign-out` | Keluar | Login |
| POST | `/auth/refresh_token` | Minta access token baru memakai refresh token (cookie) | Login |
| POST | `/auth/change-password` | Ganti password sendiri; semua sesi lain dicabut | Login |
| GET | `/auth/show?data=unverified&limit=50&page=1` | Daftar akun beserta `status` & `is_verified` (filter: `unverified`, `all`, `aktif`, `resign`, `phk`, `pensiun`) | Admin |
| POST | `/auth/verify-email` | Verifikasi akun berdasarkan email | Admin |
| PATCH | `/auth/edit-status` | Ubah status kerja (`aktif`, `resign`, `phk`, `pensiun`) dan/atau `role` akun **lain**; sesi akun itu dicabut. Selalu tersisa minimal satu admin aktif | Admin |

Password minimal 8 karakter dan mengandung huruf besar, huruf kecil, angka, serta simbol.

### Barang (items)

| Method | Path | Fungsi | Akses |
| --- | --- | --- | --- |
| GET | `/items/?limit=10&page=1` | Daftar barang dengan paginasi (limit 1–100) | Login |
| GET | `/items/low-stock?limit=10&page=1` | Barang yang stoknya ≤ `min_stock`, paling kekurangan lebih dulu | Login |
| GET | `/items/detail/{item_id}` | Detail satu barang | Login |
| POST | `/items/search/` | Cari berdasarkan nama/SKU (body: `{"search": "pulpen"}`) | Login |
| POST | `/items/` | Tambah barang | Admin |
| PUT | `/items/update/{item_id}` | Ubah barang | Admin |
| DELETE | `/items/delete/{item_id}` | Hapus barang | Admin |

### Transaksi

| Method | Path | Fungsi | Akses |
| --- | --- | --- | --- |
| POST | `/transactions/` | Catat transaksi (`item_id`, `type`: `in`/`out`, `quantity`, `notes`). Header opsional `Idempotency-Key` mencegah transaksi ganda | Login |
| POST | `/transactions/search/` | Cari transaksi (`sku`, `name`, `type`, `start_date`, `end_date` = tanggal `YYYY-MM-DD`, inklusif, zona waktu `TIMEZONE`) | Login |
| GET | `/transactions/?item_id=1` | Daftar transaksi (filter barang opsional) | Login |
| GET | `/transactions/{transaction_id}` | Detail satu transaksi | Login |

## Konfigurasi

Semua konfigurasi ada di `.env` (contoh lengkap dan penjelasannya di `.env.example`).

Nilai yang perlu disesuaikan saat deploy (semuanya di `.env`):

- `ALLOWED_ORIGINS` — alamat frontend yang diizinkan (CORS), dipisah koma. Jangan `*` (cookie login dikirim).
- `ROOT_PATH` — harus sama dengan prefix di reverse proxy (Nginx); bawaan `/thorix`.
- `HOST` (bawaan `127.0.0.1`) dan `FORWARDED_ALLOW_IPS` — alamat proxy yang dipercaya untuk `X-Forwarded-For`.
- `TIMEZONE` — zona waktu untuk filter tanggal transaksi (bawaan `Asia/Jakarta`).
- `MAX_BODY_BYTES` dan `MAX_PENDING_SIGNUPS` — batas ukuran body dan antrean pendaftaran.

### Migrasi database

`create_all` hanya membuat tabel yang **belum ada**; ia tidak menambah kolom pada tabel lama. Pada database yang sudah
berjalan, jalankan dulu `migrations/001_hardening_postgresql.sql` (di salinan/staging dahulu), baru deploy versi ini.
Untuk perubahan skema berikutnya, pakai Alembic.

### Batas laju (rate limit)

Setiap endpoint punya batas permintaan, dan melebihinya dijawab **429** (dengan `Retry-After`). Pengguna yang sudah login dihitung per akun, selain itu per alamat IP. Semua angkanya ada
di `backend/core/limiter.py` (`LIMIT_LOGIN`, `LIMIT_SIGNUP`, `LIMIT_PROFILE`, `LIMIT_READ`, `LIMIT_WRITE`).
Pakai dekorator `@limit(LIMIT_...)` pada endpoint baru, dan pastikan fungsinya punya parameter
`request: Request` (wajib untuk `slowapi`).

## Frontend

- **Halaman login/profil** (`frontend/html/index.html`): HTML, CSS, dan JavaScript jadi
  satu file. Alamat API dan nama endpoint dikumpulkan di objek `CONFIG` di bagian
  atas `<script>`; ubah di sana jika backend berubah.
- **Halaman error**: `frontend/html/exceptions/_base.html` adalah kerangka bersama.
  Menambah halaman baru cukup 3 baris:

  ```jinja
  {% extends "html/exceptions/_base.html" %}
  {% set code = 418 %}
  {% set title = "Judul Singkat" %}
  {% set default_desc = "Pesan bawaan jika backend tidak mengirim detail." %}
  ```

  Lalu daftarkan kodenya di `STATUS_TEMPLATE_MAP` pada `main.py`.
  Untuk mengecek tampilannya, buka `/debug/error/<kode>` di browser.

## Sebelum deploy ke produksi

- Hapus `debug_errors.py` (atau jangan sertakan di server). `main.py` hanya memasang rute `/debug` jika berkasnya ada.
- Isi `SECRET_KEY` dengan string acak yang panjang. Produksi **wajib** `DEBUG=false` dan `HTTPS=true` (server menolak start jika tidak).
- Di balik Nginx, kirim `X-Forwarded-For` dan `X-Forwarded-Proto`, lalu isi `FORWARDED_ALLOW_IPS` dengan alamat Nginx. Pasang juga header keamanan dengan `always` dan `client_max_body_size` kecil di Nginx.
- Jalankan `pip-audit` pada dependensi, dan `pytest` sebelum deploy.
- `GET /thorix-api/ready` memeriksa koneksi database (untuk monitoring); `/health` hanya liveness.
- Penghitung batas laju disimpan di memori per proses. Untuk beberapa worker, pakai Redis (`Limiter(..., storage_uri="redis://...")` di `backend/core/limiter.py`).
- Ganti `PASSWORD` admin pertama dengan password yang kuat (maks. 72 byte), ubah lewat `/auth/change-password` setelah masuk pertama kali, lalu hapus dari `.env`.
- Jejak audit (siapa mengubah barang/akun) tersimpan di tabel `audit_log`.