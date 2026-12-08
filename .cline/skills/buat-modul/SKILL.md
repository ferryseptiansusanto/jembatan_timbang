---
name: buat-modul
description: Scaffold struktur modul fitur baru dengan pola MVVC lengkap (_state, _logic, _view, _coordinator). Gunakan saat membangun modul fitur baru di modules/.
---
### Membuat Modul Fitur MVVC Baru

Gunakan skill ini saat membuat modul baru di dalam `modules/<nama_modul>/`. Ikuti `.cline/rules/02-architecture-mvvc.md` dan `03-flet-ui.md`.

#### 1. Siapkan 4 Berkas Komponen Wajib
Buat direktori `modules/<nama_modul>/` beserta `__init__.py` dan 4 berkas utama:
1. **`<nama_modul>_state.py` (ViewModel / State):**
   - Wajib berupa `@dataclass` murni dengan `from __future__ import annotations`.
   - Menampung state input form, daftar entitas tampilan, status `is_loading: bool = False`, `error_message: str = ""`, dan `success_message: str = ""`.
   - **Dilarang mengimpor `flet` maupun `sqlalchemy`.**
2. **`<nama_modul>_logic.py` (Business Logic & DB Operations):**
   - Mewarisi `BaseLogic` dari `core/base_logic.py`.
   - Berisi validasi aturan bisnis (`ValueError("Pesan Bahasa Indonesia")`), kalkulasi `Decimal`, pengelolaan file aset (jika ada), dan operasi database melalui `_mutate()`.
   - **Dilarang mengimpor `flet` atau komponen UI apa pun.**
3. **`<nama_modul>_view.py` (Pure Flet 1.x UI):**
   - Membangun widget Flet `>= 1.1.4` (`ft.Button`, `ft.Colors`, `ft.Icons`, `ft.Alignment`, `ft.Padding`) berdasarkan atribut pada `State`.
   - Mendelegasikan seluruh event (`on_click`, `on_change`, `on_submit`) ke metode pada `Coordinator`.
   - **Dilarang mengimpor `sqlalchemy` atau menghitung rumus bisnis.**
4. **`<nama_modul>_coordinator.py` (Orchestrator):**
   - Menerima event dari `View`, memanggil metode `Logic` (atau task asinkron `page.run_task` + `asyncio.to_thread` untuk operasi I/O berat), memperbarui `State`, dan memanggil `view.update()`.

#### 2. Integrasi Navigasi
- Daftarkan coordinator modul baru ke `core/app_coordinator.py` sesuai pembagian 5 menu utama (`File`, `Master Data`, `Transaksi`, `Laporan`, `Settings`) dan terapkan penjagaan hak akses peran (`ADMIN`, `SUPERVISOR`, `OPERATOR`).

#### 3. Verifikasi Kepatuhan Batas Layer
- Periksa ulang seluruh baris `import` di keempat file modul untuk memastikan tidak ada pelanggaran batas dependensi MVVC.
