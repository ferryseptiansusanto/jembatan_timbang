---
name: buat-migrasi
description: Buat dan tinjau revisi migrasi database Alembic untuk perubahan model SQLAlchemy. Gunakan saat tabel, kolom, constraint, index, atau tipe database berubah.
---
### Membuat Migrasi Alembic

Gunakan skill ini setiap kali terjadi perubahan skema model SQLAlchemy. Ikuti `.cline/rules/04-sqlalchemy-core.md` dan varian database aktif (`05-1`, `05-2`, atau `05-3`).

#### 1. Periksa Konteks dan Kesiapan
- Baca file model aktual di `models/` dan konfigurasi `alembic/env.py`; jangan mengasumsikan struktur sudah sinkron.
- Pastikan `alembic/env.py` mengimpor seluruh model melalui barrel `models/__init__.py` ke dalam `Base.metadata`.
- Periksa `uv run alembic heads` dan revisi terakhir di `alembic/versions/` agar graph migrasi tidak bercabang (*multiple heads*).
- Pastikan `DATABASE_URL` tersedia di `.env` tanpa mencetak nilainya ke terminal/log.
- Jangan pernah menyunting file revisi lama yang sudah diterapkan; selalu buat revisi baru.

#### 2. Generate Revisi
Gunakan pesan singkat dan deskriptif dalam `snake_case`, satu perubahan logis per revisi:
```bash
uv run alembic revision --autogenerate -m "add_do_and_photo_paths_to_tickets"
```

#### 3. Tinjau Revisi Secara Manual Sebelum Menerapkan
Periksa skrip baru di `alembic/versions/` dan pastikan:
- Fungsi `upgrade()` dan `downgrade()` saling membatalkan dengan simetris dan bersih.
- Setiap `ForeignKey` memiliki parameter `ondelete` yang sesuai dengan definisi model.
- Kolom baru `nullable=False` pada tabel yang sudah memiliki data dilengkapi `server_default` atau skrip *backfill* aman.
- Tipe `ENUM` pada PostgreSQL dibuat dan dihapus dengan urutan yang benar saat `downgrade()`.
- Tidak ada operasi `drop_table` atau `drop_column` tidak sengaja akibat *metadata drift*.

#### 3.5 Migrasi Destruktif (`DROP COLUMN` / `DROP TABLE`)
Bila revisi akan menghapus kolom atau tabel, ikuti subbagian **"Migrasi Destruktif"** pada `.cline/rules/04-sqlalchemy-core.md`:
1. Backup `pg_dump -Fc` dan catat `uv run alembic current` **sebelum** mengeksekusi apa pun.
2. Jalankan preflight penghitungan baris terdampak; hentikan bila ada data tanpa backup.
3. Backfill ke struktur baru **di dalam `upgrade()` yang sama**, lalu bandingkan jumlah baris (selisih → `raise` agar transaksi DDL dibatalkan).
4. `op.execute("SET LOCAL lock_timeout = '5s'")` sebelum DDL yang membutuhkan `ACCESS EXCLUSIVE`.
5. `downgrade()` wajib `add_column` + backfill balik, dan docstring revisi mencatat data yang tidak dapat dipulihkan.
6. Rehearsal `upgrade head` → `downgrade <revisi sebelumnya>` → `upgrade head` pada `TEST_DATABASE_URL`.

#### 4. Strategi Backfill Data Aman
Untuk perubahan nama kolom atau konversi menjadi `nullable=False`:
1. Tambahkan kolom baru sebagai `nullable=True` terlebih dahulu.
2. Jalankan pembaruan data (*backfill*) menggunakan parameter terikat SQLAlchemy (dilarang menyusun string SQL mentah dari input).
3. Terapkan `nullable=False` atau hapus kolom lama pada revisi berikutnya.

#### 5. Verifikasi & Aturan Penerapan
- Uji jalankan `upgrade head` dan `downgrade -1` pada database pengujian terisolasi (`TEST_DATABASE_URL` atau SQLite test).
- **Dilarang menjalankan `uv run alembic upgrade head` pada database produksi pengguna tanpa konfirmasi eksplisit.**
- Dilarang memakai `Base.metadata.create_all()` untuk menggantikan migrasi Alembic.
