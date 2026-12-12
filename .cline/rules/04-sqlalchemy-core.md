# 04 — SQLAlchemy 2.0 & Alembic Core Rules (Reusable)

## Standar Penulisan ORM SQLAlchemy 2.0

1. **Declarative Modern:** Wajib menggunakan `DeclarativeBase`, `Mapped[...]`, dan `mapped_column(...)`. Dilarang menggunakan gaya lama `Column(...)` tanpa `Mapped`.
2. **Query Style:** Wajib menggunakan `select(...)`, `update(...)`, dan `delete(...)` dengan `session.execute(...)` atau `session.scalars(...)`. Dilarang keras menggunakan legacy `session.query(...)`.
3. **Presisi Angka:** Seluruh kolom nilai berat, kuantitas presisi, persentase, atau nominal keuangan wajib menggunakan `Numeric(12, 2)` (atau `Numeric(14, 4)`) di database dan tipe `decimal.Decimal` di Python. Dilarang menggunakan `float` untuk kalkulasi bisnis.
4. **Timestamp & Audit:** Gunakan `AuditMixin` (`created_at`, `updated_at`) pada seluruh tabel utama dan sertakan `ondelete` yang eksplisit pada setiap `ForeignKey`.

## Pengelolaan Skema dengan Alembic

- Seluruh perubahan struktur tabel/kolom/index wajib melalui revisi **Alembic** (`uv run alembic revision --autogenerate -m "..."`).
- Setiap skrip migrasi wajib memiliki fungsi `upgrade()` dan `downgrade()` yang valid dan teruji.
- Dilarang menggunakan `Base.metadata.create_all()` untuk database pengembangan maupun produksi (hanya diizinkan di dalam fixture test terisolasi).

## Migrasi Destruktif (`DROP COLUMN` / `DROP TABLE`)

Operasi yang berpotensi menghilangkan data wajib mengikuti prosedur berikut tanpa pengecualian:

1. **Backup fisik wajib lebih dulu:** `pg_dump -Fc` ke `%TEMP%` atau direktori backup (binari PostgreSQL di Windows tidak ada di `PATH`, gunakan `C:\Program Files\PostgreSQL\<versi>\bin\pg_dump.exe`), lalu verifikasi ukuran berkas > 0 dan catat hasil `uv run alembic current`.
2. **Preflight terukur:** hitung baris yang akan terdampak (misal tiket yang masih memiliki path foto lama) dan laporkan angkanya sebelum mengeksekusi apa pun. Bila jumlah > 0 dan backup belum tersedia, **hentikan** pekerjaan.
3. **Backfill sebelum hapus:** salin data ke struktur baru **di dalam `upgrade()` yang sama**, lalu bandingkan jumlah baris hasil salinan dengan jumlah baris sumber. Selisih sekecil apa pun → `raise RuntimeError` agar transaksi DDL dibatalkan.
4. **`lock_timeout` eksplisit:** `op.execute("SET LOCAL lock_timeout = '5s'")` di awal `upgrade()` supaya `DROP COLUMN` gagal cepat alih-alih mengunci tabel tanpa batas waktu.
5. **`downgrade()` mengembalikan data:** `add_column` → backfill balik dari tabel baru → baru bersihkan struktur baru. Data yang tidak dapat dipulihkan (misal hanya satu nilai per slot) wajib dicatat di docstring revisi.
6. **Rehearsal di database uji:** `upgrade head` → verifikasi isi → `downgrade <revisi sebelumnya>` → verifikasi kolom dan data kembali → `upgrade head` lagi, seluruhnya pada `TEST_DATABASE_URL`.
7. **Revisi lama tidak boleh disunting** setelah pernah diterapkan; perbaikan dilakukan melalui revisi baru.

Catatan PostgreSQL: DDL bersifat transaksional, sehingga kegagalan di tengah `upgrade()` membatalkan seluruh perubahan termasuk baris `alembic_version`. Jangan mengulang `upgrade` tanpa memeriksa `alembic current` lebih dulu.
