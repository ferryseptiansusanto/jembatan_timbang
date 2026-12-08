---
disabled: true
---
# 05-1 — Database Variant: SQLite (Local Single-PC)

*(Catatan: File ini dinonaktifkan pada proyek Jembatan Timbang Client-Server karena menggunakan PostgreSQL `05-2-db-postgresql.md`. Aktifkan kembali hanya jika membangun aplikasi desktop lokal tunggal).*

## Konfigurasi Engine & Concurrency

1. **WAL Mode & Foreign Keys:** Wajib mengaktifkan `PRAGMA journal_mode=WAL;` dan `PRAGMA foreign_keys=ON;` pada event `connect` SQLAlchemy engine agar pembacaan latar belakang dan UI tidak saling mengunci (`database is locked`).
2. **Alembic Batch Mode:** Wajib mengaktifkan `render_as_batch=True` pada `alembic/env.py` karena SQLite memiliki keterbatasan pada perintah `ALTER TABLE`.
3. **Testing In-Memory:** Gunakan `sqlite:///:memory:` dengan `StaticPool` pada `tests/conftest.py`.
