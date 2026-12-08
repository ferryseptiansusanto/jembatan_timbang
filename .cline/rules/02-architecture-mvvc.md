# 02 — MVVC Architecture & Unidirectional Data Flow (Reusable)

## Pola Pemisahan 4 Lapisan (`Model` – `View` – `ViewModel/State` – `Coordinator`)

Setiap modul fitur di bawah `modules/<nama_modul>/` wajib dipisahkan secara ketat menjadi 4 komponen:

1. **Model (`models/`):** Hanya berisi definisi tabel SQLAlchemy 2.0 dan relasi database.
2. **State / ViewModel (`*_state.py`):** Wajib berupa `@dataclass` Python murni yang menampung seluruh state reaktif layar (input form, daftar data, status loading, `error_message`, `success_message`). Dilarang mengimpor `flet` maupun `sqlalchemy`.
3. **Logic (`*_logic.py`):** Mewarisi `BaseLogic` dari `core/base_logic.py`. Menampung seluruh aturan bisnis, kalkulasi, dan operasi sesi database. Dilarang mengimpor `flet` atau komponen UI apa pun agar dapat diuji 100% secara headless dengan `pytest`.
4. **View (`*_view.py`):** Murni merender kontrol visual Flet 1.x berdasarkan `State` dan meneruskan seluruh event pengguna ke `Coordinator`. Dilarang mengimpor `sqlalchemy`, mengakses sesi database, atau menghitung rumus bisnis.
5. **Coordinator (`*_coordinator.py`):** Penghubung utama antara `View`, `State`, `Logic`, dan `Hardware`. Menerima event dari `View`, menjalankan metode `Logic` atau task asinkron, memperbarui `State`, dan memicu `view.update()`.

## Pola `_mutate()` Wrapper & Batas Ketergantungan

- Operasi tulis database di `*_logic.py` dibungkus melalui metode pembantu `_mutate()` pada `BaseLogic` yang menangani `session.commit()`, `session.rollback()` otomatis saat terjadi `ValueError` atau `sqlalchemy.exc.IntegrityError`, serta mengisi `state.error_message` secara seragam.
- **No Circular Imports:** `core/` dan `hardware/` dilarang keras mengimpor dari `modules/`. Komunikasi lintas modul menggunakan fungsi query stateless pada `*_service.py`.
