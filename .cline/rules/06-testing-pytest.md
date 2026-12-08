# 06 — Testing Convention with Pytest (Reusable)

## Framework & Target Cakupan

| Tool | Fungsi |
| --- | --- |
| `pytest` | Test runner utama |
| `pytest-cov` | Laporan cakupan kode (minimal **80%** untuk `modules/` dan `hardware/`) |
| `pytest-mock` | Mocking perangkat keras, jaringan, dan file picker |

## Struktur Folder Pengujian

```text
tests/
├── conftest.py                  # Fixture: DB session terisolasi, seed users, & mock hardware
├── unit/                        # Pengujian headless pada *_logic.py, *_state.py, & parser
├── integration/                 # Pengujian transaksi database, constraint unik, & audit log
└── e2e/                         # Pengujian alur penuh antar modul & coordinator
```

## Aturan Pengujian Wajib

1. **Isolasi Database:** Gunakan database pengujian yang terisolasi pada `conftest.py` (sesuai varian database aktif di `05-*`: SQLite in-memory dengan `StaticPool` atau test database PostgreSQL/MySQL terpisah). Setiap test wajib berjalan bersih tanpa kebocoran data antar test.
2. **Headless Logic Testing:** Seluruh aturan bisnis di `*_logic.py` wajib dapat diuji 100% tanpa menginisialisasi jendela GUI Flet.
3. **Skenario Wajib per Task:** Setiap task wajib mencakup:
   - **Happy Path:** Alur normal berhasil sesuai spesifikasi.
   - **Edge Case:** Nilai batas minimum/maksimum, kalkulasi pembulatan `Decimal`, dan kondisi opsional (null/kosong).
   - **Negative Case:** Penolakan input tidak valid (`ValueError`), pelanggaran hak akses peran, duplikasi data (`IntegrityError`), dan kegagalan koneksi eksternal tanpa crash.
