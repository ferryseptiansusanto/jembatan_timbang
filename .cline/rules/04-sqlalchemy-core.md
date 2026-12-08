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
