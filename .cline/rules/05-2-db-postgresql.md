# 05-2 — Database Variant: PostgreSQL (Client-Server)

## Konfigurasi Engine & Koneksi

1. **Driver Standar:** Gunakan driver **`psycopg`** (v3) dengan format URL `postgresql+psycopg://user:password@host:5432/dbname`.
2. **Connection Pooling:** Konfigurasikan `pool_pre_ping=True`, `pool_size=10`, dan `max_overflow=20` pada `create_engine(...)` di `core/database.py` agar koneksi dari banyak PC klien (Pos Timbang, Gudang, Finance) tetap stabil dan otomatis pulih jika koneksi jaringan sempat terputus.
3. **Tipe Data & Waktu:** Gunakan `DateTime(timezone=True)` (`TIMESTAMPTZ`) untuk seluruh pencatatan waktu transaksi lintas klien.

## Migrasi & Pengujian PostgreSQL

1. **Alembic Standar:** Gunakan konfigurasi Alembic standar (`render_as_batch=False`). Perhatikan pembuatan dan penghapusan tipe `ENUM` native PostgreSQL saat menulis fungsi `downgrade()`.
2. **Isolasi Database Pengujian:** Pada `tests/conftest.py`, gunakan database pengujian PostgreSQL terpisah (`TEST_DATABASE_URL`) dengan membungkus setiap test case dalam transaksi yang di-`rollback()` di akhir test agar pengujian berlangsung cepat dan bersih.
3. **Penyimpanan Aset Gambar:** Jangan menyimpan file biner gambar (BLOB) di dalam tabel PostgreSQL. Simpan gambar di penyimpanan file terpusat (`BASE_IMAGE_URL`) dan simpan path URL relatifnya sebagai `String(255)`.
