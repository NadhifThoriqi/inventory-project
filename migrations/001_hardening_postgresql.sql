-- Migrasi 001 — hardening (PostgreSQL). Aman dijalankan berulang (idempotent).
-- PENTING: skrip ini BELUM diuji di PostgreSQL oleh penyusunnya. Coba di salinan/staging dahulu,
-- dan cadangkan database sebelum menjalankannya.
-- Tabel baru (audit_log) dibuat otomatis oleh aplikasi (create_all); skrip ini hanya untuk
-- tabel yang SUDAH ada.

BEGIN;

-- 1. Kolom pencabutan sesi (aplikasi versi baru memerlukannya)
ALTER TABLE auth ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0;

-- 2. Kunci idempotensi transaksi
ALTER TABLE "transaction" ADD COLUMN IF NOT EXISTS client_ref VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_trx_user_ref ON "transaction" (user_id, client_ref);

-- 3. Constraint CHECK. Gagal bila data lama melanggar (mis. stok negatif): perbaiki datanya dulu.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_item_stock_nonneg') THEN
    ALTER TABLE item ADD CONSTRAINT ck_item_stock_nonneg CHECK (stock >= 0);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_item_min_stock_nonneg') THEN
    ALTER TABLE item ADD CONSTRAINT ck_item_min_stock_nonneg CHECK (min_stock >= 0);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_trx_quantity_pos') THEN
    ALTER TABLE "transaction" ADD CONSTRAINT ck_trx_quantity_pos CHECK (quantity > 0);
  END IF;
END $$;

-- 4. (Opsional, untuk pencarian barang pada data besar)
-- CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- CREATE INDEX IF NOT EXISTS ix_item_name_trgm ON item USING gin (name gin_trgm_ops);
-- CREATE INDEX IF NOT EXISTS ix_item_sku_trgm  ON item USING gin (sku  gin_trgm_ops);

COMMIT;
