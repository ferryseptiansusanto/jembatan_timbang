---
name: buat-model
description: Buat atau perbarui model tabel SQLAlchemy 2.0 per domain beserta barrel models/__init__.py. Gunakan saat menambah entitas data baru.
---
### Membuat Model SQLAlchemy 2.0

Gunakan skill ini saat membuat tabel baru atau memperbarui kolom di `models/`. Ikuti `.cline/rules/04-sqlalchemy-core.md` dan `20-1-app-blueprint.md`.

#### 1. Inspeksi Struktur Model yang Ada
- Periksa `models/base.py` untuk memastikan pewarisan `DeclarativeBase` dan `AuditMixin` (`created_at`, `updated_at`).
- Periksa file domain terkait (`models/auth.py`, `models/master.py`, `models/transaction.py`) agar tidak terjadi duplikasi nama tabel maupun *circular import*.

#### 2. Standar Penulisan Kolom & Tipe Data
- Wajib menyertakan `from __future__ import annotations`.
- Gunakan `Mapped[...]` dan `mapped_column(...)` (SQLAlchemy 2.0 style).
- **Angka Presisi (Berat/Persentase/Nominal):** Gunakan `Mapped[Decimal] = mapped_column(Numeric(12, 2))` atau `Numeric(14, 4)`. Dilarang menggunakan `Float`.
- **Timestamp:** Gunakan `DateTime(timezone=True)` untuk PostgreSQL (`05-2`) agar konsisten lintas klien.
- **Asset Gambar / Dokumen:** Simpan hanya path URL relatif (`Mapped[Optional[str]] = mapped_column(String(255), nullable=True)`). Dilarang menyimpan `LargeBinary` / BLOB di database.
- **Relasi & Index:** Tambahkan `index=True` pada kolom pencarian utama (`ticket_no`, `plate_number`, `do_number`) dan tentukan `ondelete="RESTRICT"` atau `"SET NULL"` secara eksplisit pada setiap `ForeignKey`.

#### 3. Daftarkan di Barrel `models/__init__.py`
- Ekspor seluruh kelas model baru di `models/__init__.py` dan cantumkan di `__all__` agar otomatis terbaca oleh Alembic `autogenerate`.

#### 4. Verifikasi
- Lanjutkan dengan skill `buat-migrasi` untuk menghasilkan skrip Alembic, lalu tulis pengujian constraint database menggunakan skill `buat-test`.
