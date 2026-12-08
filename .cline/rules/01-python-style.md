# 01 — Python Code Style & Error Handling (Reusable)

## Bahasa & Penamaan

- **Bahasa Kode:** Komentar, docstrings, pesan log, dan nama identifier wajib Bahasa Inggris (`snake_case` untuk fungsi/variabel/modul, `PascalCase` untuk kelas, `UPPER_CASE` untuk konstanta).
- **Bahasa Antarmuka:** Seluruh label UI, pesan error (`state.error_message`), dan notifikasi sukses (`state.success_message`) wajib Bahasa Indonesia.

## Formatting & Type Hints

- **PEP 8:** Indentasi 4 spasi, panjang baris maksimal 88 karakter, dua baris kosong antar definisi tingkat atas.
- **Future Annotations:** Wajib menyertakan `from __future__ import annotations` di bagian atas setiap modul.
- **Type Hints Wajib:** Setiap fungsi dan metode wajib mendeklarasikan tipe parameter dan tipe kembalian secara eksplisit.
- **Urutan Import:** Standard Library -> Third-Party -> First-Party (`core`, `hardware`, `models`, `modules`).

## Logging & Penanganan Error

- **Logging Modul:** Gunakan `logging.getLogger(__name__)` di level modul. Dilarang keras menggunakan `print()`.
- **Validasi di Batas Logic:** Validasi aturan bisnis dilakukan di layer `Logic` dengan melempar `ValueError("Pesan Bahasa Indonesia")` atau custom exception dari `core/exceptions.py`.
- **Database Integrity:** Tangkap `sqlalchemy.exc.IntegrityError` di batas transaksi (`_mutate()`) dan ubah menjadi pesan error yang ramah bagi pengguna.
