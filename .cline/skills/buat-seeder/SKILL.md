---
name: buat-seeder
description: Buat skrip seeder data awal atau data master yang idempoten (aman dijalankan berulang kali tanpa duplikasi). Gunakan saat menyiapkan data awal sistem.
---
### Membuat Skrip Seeder Idempoten

Gunakan skill ini saat membuat skrip pengisian data awal (seperti akun `ADMIN` bawaan, konfigurasi default `ScaleConfig`, atau master `VehicleType`). Ikuti `.cline/rules/04-sqlalchemy-core.md`.

#### 1. Prinsip Idempotensi (Non-Negotiable)
- Skrip seeder wajib **aman dijalankan berkali-kali** (`uv run python -m core.seeder`) tanpa menimbulkan `IntegrityError` atau menggandakan baris data.
- Selalu lakukan pengecekan eksistensi terlebih dahulu menggunakan `select(...)` berdasarkan kunci unik alami (misal `username == "admin"` atau nama konfigurasi default) sebelum melakukan `session.add(...)`.

#### 2. Keamanan Kredensial Default
- Password dan PIN default harus di-hash menggunakan helper keamanan di `core/security.py` (misal `bcrypt` / `argon2` / `pbkdf2_sha256`). Dilarang menyimpan teks polos.
- Nilai awal sensitif dapat dibaca dari variabel lingkungan (`.env`) dengan nilai fallback lokal yang aman.

#### 3. Transaksi Atomik & Logging
- Bungkus proses seeding dalam satu transaksi `session.begin()` dengan `rollback()` otomatis jika terjadi kegagalan.
- Gunakan `logger.info(...)` untuk mencatat jumlah baris baru yang ditambahkan vs baris yang dilewati karena sudah ada.

#### 4. Verifikasi Pengujian
- Tulis test unit/integrasi yang menjalankan fungsi seeder **dua kali berturut-turut** pada database test untuk membuktikan jumlah baris tetap konsisten dan tidak terjadi error.
