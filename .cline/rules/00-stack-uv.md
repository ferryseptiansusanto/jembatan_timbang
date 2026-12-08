# 00 — Tech Stack, Runtime & Package Management (`uv`)

## Runtime & Package Manager

- **Python:** `>= 3.12`
- **Package Manager:** Wajib menggunakan **`uv`** (`uv add`, `uv run`, `uv sync`). Dilarang menggunakan `pip install` langsung atau mengedit `pyproject.toml` secara manual tanpa `uv lock`.
- **UI Framework:** `flet >= 1.1.4`
- **ORM & Migrasi:** `sqlalchemy >= 2.0` dan `alembic`
- **Testing:** `pytest`, `pytest-cov`, `pytest-mock`

## Keamanan Environment & Konfigurasi

- Seluruh kredensial database (`DATABASE_URL`), URL kamera CCTV, dan pengaturan lingkungan disimpan di file `.env` (dibaca melalui `python-dotenv` atau `pydantic-settings`).
- File `.env` wajib tercantum di `.gitignore` dan tidak boleh dicetak ke log maupun di-commit ke repositori. Sediakan `.env.example` sebagai templat.
