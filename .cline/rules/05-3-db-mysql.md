---
disabled: true
---
# 05-3 — Database Variant: MySQL / MariaDB (Reusable)

*(Aktifkan file ini dan matikan `05-1` serta `05-2` jika proyek baru menggunakan MySQL atau MariaDB).*

## Konfigurasi Engine & Skema

1. **Driver & Charset:** Gunakan `mysql+pymysql://user:password@host:3306/dbname?charset=utf8mb4` dengan `pool_pre_ping=True` dan `pool_recycle=3600`.
2. **Panjang String:** Seluruh kolom `String` yang diindeks (`index=True` atau `unique=True`) wajib mendeklarasikan panjang eksplisit (misal `String(191)` atau `String(255)`).
