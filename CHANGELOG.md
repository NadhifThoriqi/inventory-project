## - 2026-12-02

### Added (Fitur Baru)
- **Keamanan & Audit:** Menambahkan sistem *rate limiting* (`backend/core/limiter.py`) dan pencatatan *audit log* (`backend/models/audit.py`, `backend/services/audit.py`).
- **Database:** Menambahkan skrip migrasi PostgreSQL (`migrations/001_hardening_postgresql.sql`) beserta 2 tabel baru untuk penguatan keamanan (*hardening*).
- **Testing & Linting:** Menambahkan pengujian otomatis API menggunakan Pytest (`tests/test_api.py`) serta konfigurasi *type-checking* (`mypy.ini`, `pyrightconfig.json`).
- **Dokumentasi:** Menambahkan panduan halaman (`docs/pages.md`) dan tangkapan layar antarmuka untuk peran Admin & Staff (Desktop & Mobile).

### Fixed (Perbaikan)
- Memperbaiki *bug* keamanan dan menstandarisasi penanganan *error* aplikasi (`backend/core/errors.py`).
