---
name: buat-service
description: Buat helper query lintas-modul yang stateless (*_service.py) untuk mencegah circular import antar modul MVVC. Gunakan saat satu modul membutuhkan data baca dari modul lain.
---
### Membuat Cross-Module Stateless Service (`*_service.py`)

Gunakan skill ini ketika sebuah modul (misalnya `weighing` atau `dashboard`) membutuhkan data dari domain lain (misalnya `master_data` atau `settings`) tanpa melanggar aturan larangan *circular import*. Ikuti `.cline/rules/02-architecture-mvvc.md` dan `04-sqlalchemy-core.md`.

#### 1. Batasan Arsitektur Service
- File `*_service.py` bersifat **stateless** (berisi fungsi murni atau metode statis yang menerima `session: Session` sebagai parameter pertama).
- Fokus utama service adalah operasi **baca/query lintas domain** (seperti lookup kendaraan hybrid, mengambil parameter `ScaleConfig` aktif, atau menghitung ringkasan harian).
- Dilarang menyimpan state UI atau mengimpor `flet` dan `*_coordinator.py`.

#### 2. Standar Query & Performa
- Gunakan `select(...)` SQLAlchemy 2.0 dengan proyeksi kolom atau `joinedload` / `selectinload` agar terhindar dari masalah *N+1 query* pada koneksi client-server PostgreSQL.
- Gunakan `Decimal` untuk seluruh nilai agregasi berat (`func.sum`, `func.coalesce(..., Decimal("0.00"))`).
- Deklarasikan *type hints* lengkap pada seluruh parameter dan tipe kembalian (gunakan `@dataclass(frozen=True)` DTO bila mengembalikan struktur gabungan lintas tabel).

#### 3. Verifikasi
- Tambahkan pengujian unit pada `tests/unit/` untuk memverifikasi akurasi query, perilaku saat data kosong (`None` / `0`), dan performa tanpa *N+1 query*.
