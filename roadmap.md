# Roadmap Pengembangan Aplikasi Jembatan Timbang (Weighbridge)

Dokumen ini merupakan cetak biru (*blueprint*) fungsional, arsitektur **MVVC (Model – View – ViewModel/State – Coordinator)**, dan panduan eksekusi bertahap untuk membangun aplikasi desktop **Jembatan Timbang** menggunakan **Python, Flet v1+, SQLite (WAL Mode), dan SQLAlchemy 2.0** bersama AI Coding Agent (**Cline**).

---

## Bagian I — Penjelasan Desain Sistem & Arsitektur

### 1. Ringkasan Keputusan Desain & Spesifikasi Fungsional

Seluruh fitur utama dirancang untuk menjawab realitas operasional jembatan timbang di lapangan dengan tetap menjaga integritas data dan keamanan (*anti-fraud*):

1. **Autentikasi Pengguna & Hak Akses (*Role-Based Access*):**
   - Layar **Login** mendukung pemilihan cepat *Username / ID Operator* (*dropdown/autocomplete*) + input *Password/PIN* (mendukung tombol `Enter` untuk masuk) guna mempercepat pergantian *shift*.
   - Pembagian peran: **Admin**, **Supervisor**, dan **Operator**. Menu `Settings` serta tindakan sensitif (`VOID`, *override* toleransi, input manual) terkunci khusus untuk Admin/Supervisor.
   - Fitur **Ganti Operator / Lock Screen** cepat tanpa menutup aplikasi agar koneksi port serial tetap aktif.

2. **Welcome Dashboard Real-Time:**
   - Menampilkan status koneksi indikator timbangan (*Connected / Disconnected*) dan pembacaan berat terkini secara langsung.
   - Menampilkan ringkasan harian: jumlah kendaraan di dalam area (`OPEN`), total transaksi selesai (`CLOSED`), dan akumulasi tonase bersih hari ini.
   - Menyediakan tombol pintasan cepat (*Quick Action*, pintasan `F2`) menuju layar penimbangan utama.

3. **Struktur 5 Menu Utama Desktop:**
   - **File:** Profil & Ganti Password, Ganti Operator / Lock Screen, Backup Database SQLite sekali klik, Keluar Aplikasi.
   - **Master Data:** Kendaraan (No. Polisi & Berat Tara Standar), Jenis Armada (rentang berat kosong standar), Relasi (Customer/Supplier), dan Material/Barang.
   - **Transaksi:** Layar Penimbangan Masuk/Keluar (akses utama), Daftar Antrean Kendaraan (`OPEN`), dan Pembatalan/Void Tiket (khusus Supervisor).
   - **Laporan:** Riwayat & Cetak Ulang Struk/Tiket, Rekapitulasi per Periode/Material/Relasi, serta Ekspor ke Excel (`.xlsx`) dan PDF.
   - **Settings:** Konfigurasi Indikator Timbangan (Port COM, Baudrate, Toleransi Stabil), Kalibrasi & Ambang Batas Toleransi, Pengaturan Printer & Kop Perusahaan, serta Manajemen User.

4. **Manajemen Kendaraan Hybrid (*Flexible Lookup*):**
   - Kolom Nomor Polisi menggunakan input ketik bebas (*free-text*, otomatis huruf kapital & normalisasi spasi/tanda baca) agar truk vendor/ekspedisi luar tetap dapat langsung diproses tanpa hambatan.
   - Dilengkapi *smart autocomplete* yang mencari kecocokan dari **Master Kendaraan** maupun **riwayat transaksi sebelumnya**, opsi centang *Simpan ke Master Data*, serta peringatan kuning (*soft warning*) jika berat kosong menyimpang jauh dari berat tara historis.

5. **Auto-Detect Gross, Tara, Netto & Arah Arus Barang:**
   - Penentuan otomatis saat **Timbang 2** berdasarkan perbandingan terbesar:
     - $\text{Gross (Bruto)} = \max(\text{Timbang 1}, \text{Timbang 2})$
     - $\text{Tara (Kosong)} = \min(\text{Timbang 1}, \text{Timbang 2})$
     - $\text{Netto (Bersih)} = \text{Gross} - \text{Tara}$
   - Arah transaksi terdeteksi otomatis: **Penerimaan/Bongkar (`IN`)** jika $\text{Timbang 1} > \text{Timbang 2}$, dan **Pengiriman/Muat (`OUT`)** jika $\text{Timbang 2} > \text{Timbang 1}$.
   - Dilengkapi kotak **Live Preview** kalkulasi sebelum operator menekan tombol simpan.

6. **Validasi Toleransi 2 Lapis (*Load Cell Error* + *Minimal Muatan*):**
   - Menu **Settings** menyediakan 4 parameter konfigurasi otomatis:
     1. Jumlah *Load Cell* (pcs)
     2. Kapasitas per *Load Cell* (kg)
     3. Persentase *Error Load Cell* (%)
     4. Minimal Muatan Diterima (kg)
   - Sistem menghitung otomatis:
     $$\text{Margin Error} = \text{Jumlah Load Cell} \times \text{Kapasitas per Unit} \times \%\text{Error}$$
     $$\text{Ambang Batas Selisih Valid} > \text{Minimal Muatan Diterima} + \text{Margin Error}$$
   - Jika selisih berat $\le$ ambang batas valid, transaksi normal ditolak dan operator diarahkan untuk memilih **Tutup sebagai Batal Muat (`Zero-Net`)** atau meminta **Otorisasi PIN Supervisor** (untuk kasus pengiriman sampel ringan).

---

### 2. Arsitektur MVVC (`Model` – `View` – `ViewModel/State` – `Coordinator`)

Setiap modul fitur (`auth`, `dashboard`, `master_data`, `weighing`, `history`, `settings`) wajib dipisahkan ke dalam 4 komponen:
- **Model (`models/`):** Representasi tabel SQLAlchemy 2.0 dan aturan integritas skema database.
- **State / ViewModel (`*_state.py`):** `@dataclass` murni menampung data reaktif UI tanpa import `flet` maupun `sqlalchemy`.
- **Logic (`*_logic.py`):** Aturan bisnis murni, validasi, kalkulasi, dan transaksi database SQLAlchemy 2.0 (bebas `flet`).
- **View (`*_view.py`):** Komponen UI Flet 1.x yang membaca dari `State` dan meneruskan aksi user ke `Coordinator` (bebas `sqlalchemy` dan rumus bisnis).
- **Coordinator (`*_coordinator.py`):** Pengendali alur yang menghubungkan `View`, `State`, `Logic`, dan `Hardware`.

---

### 3. Ringkasan Peta Jalan per Fase (Fase 0 – Fase 4)

| Fase | Fokus Utama | Modul & Komponen MVVC | Kriteria Selesai (*Milestone*) |
| :--- | :--- | :--- | :--- |
| **Fase 0** | **Fondasi Proyek, DB, & Autentikasi** | `core/`, `models/`, `modules/auth/` (`state`, `logic`, `view`, `coordinator`) | Aplikasi Flet v1+ berjalan stabil dengan pemisahan MVVC, SQLite WAL aktif, login berbasis peran berfungsi, dan kerangka 5 menu utama siap. |
| **Fase 1** | **Koneksi Perangkat Keras & Settings** | `hardware/serial_reader.py`, `modules/settings/` (`state`, `logic`, `view`, `coordinator`), Menu `File` | Pembacaan berat *real-time* asinkron tampil mulus tanpa membekukan UI, dan ambang batas toleransi terhitung otomatis. |
| **Fase 2** | **Master Data & Kendaraan Hybrid** | `modules/master_data/` (`state`, `logic`, `view`, `coordinator`) | Operator dapat mencari armada rutin secara instan maupun memproses truk vendor baru tanpa keluar dari layar penimbangan. |
| **Fase 3** | **Inti Transaksi & Anti-Fraud** | `modules/dashboard/`, `modules/weighing/` (`state`, `logic`, `view`, `coordinator`) | Siklus timbang 1 dan 2 berjalan akurat, aturan anti-fraud dan toleransi *load cell* aktif, serta jejak audit tercatat lengkap. |
| **Fase 4** | **Pelaporan, Cetak Struk, & Packaging** | `modules/history/` (`state`, `logic`, `view`, `coordinator`), `PyInstaller` | Cetak struk PDF, ekspor Excel, *test coverage* $\ge 80\%$, dan aplikasi siap instalasi di pos jembatan timbang. |

---

### 4. Indikator Keberhasilan Sistem (*Definition of Done* Global)

1. **Kepatuhan MVVC:** Tidak ada file `*_view.py` yang mengimpor `sqlalchemy` atau menjalankan kalkulasi bisnis secara langsung, dan tidak ada `*_logic.py` yang mengimpor `flet`.
2. **Responsivitas UI:** Pembacaan indikator serial berjalan asinkron di latar belakang tanpa pernah menyebabkan aplikasi *freeze*.
3. **Integritas Data & Pengujian:** Tidak ada tiket ganda `OPEN`, tiket `CLOSED` bersifat *immutable*, seluruh pengecualian tercatat di `AuditLog`, dan cakupan pengujian `pytest-cov` minimal **80%**.

---

## Bagian II — Panduan Eksekusi Bertahap di Cline (Task, Rules, Prompt, & Validation)

### Aturan Dasar Penggunaan di Cline
- **Core Rules (Selalu Aktif `disabled: false` di semua task):** `40_code_style.md`, `41_testing.md`, dan `50_cline_execution.md`.
- **Protokol:** Jalankan **satu task per sesi perintah** secara berurutan. Pastikan bagian **Validation** pada task saat ini sudah `PASS` sebelum berpindah ke task berikutnya.

---

### Fase 0 — Fondasi Proyek, Database, & Autentikasi

#### Task 0.1.1 — Inisialisasi Struktur Proyek MVVC & SQLite WAL Mode
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Nonaktifkan `20_weighbridge_domain.md`)*
* **Prompt:**
  > "Kerjakan Task T0.1.1 — Inisialisasi Struktur Proyek MVVC & Konfigurasi SQLite WAL Mode. Buat struktur direktori modular (`core/`, `hardware/`, `models/`, `modules/{auth,dashboard,weighing,master_data,history,settings}/`, dan `tests/{unit,integration,e2e}/`), konfigurasi `core/database.py` menggunakan SQLAlchemy 2.0 dengan `PRAGMA journal_mode=WAL` serta `PRAGMA foreign_keys=ON`, buat `core/theme.py` dan `core/exceptions.py`, serta inisialisasi Alembic dengan `render_as_batch=True`. Ikuti `10_architecture_db.md` dan `50_cline_execution.md`. Satu task saja."
* **Validation:**
  > "Lakukan test integrasi koneksi database (`tests/integration/test_db_setup.py`) untuk memverifikasi `PRAGMA journal_mode` bernilai `wal`, `PRAGMA foreign_keys` aktif (`1`), serta jalankan `alembic upgrade head` dan `alembic downgrade base` tanpa error. Pastikan seluruh test PASS."

#### Task 0.1.2 — Skema Model Inti & Seeder Pengguna Awal
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, Core Rules (`40`, `41`, `50`) *(Nonaktifkan `20` & `30`)*
* **Prompt:**
  > "Kerjakan Task T0.1.2 — Skema Model Inti & Seeder Pengguna Awal. Buat `models/base.py` (`DeclarativeBase` & `AuditMixin`), `models/auth.py` (tabel `User` dengan peran `ADMIN`, `SUPERVISOR`, `OPERATOR` dan hashing password/PIN), `models/master.py` (`ScaleConfig` dengan parameter COM port serta 4 parameter kalibrasi load cell: `loadcell_count`, `loadcell_capacity_kg`, `loadcell_error_percent`, `min_net_weight_kg`), dan `models/transaction.py` (`AuditLog`). Buat migrasi Alembic dan skrip seeder akun Admin default serta konfigurasi timbangan bawaan."
* **Validation:**
  > "Lakukan test unit dan integrasi pada `models/` untuk memverifikasi pembuatan user per peran, validasi hash password/PIN, penyimpanan nilai default `ScaleConfig`, dan constraint database di SQLite in-memory. Pastikan seluruh test PASS."

#### Task 0.2.1 — Modul Auth MVVC & Root AppCoordinator (5 Menu Utama)
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Nonaktifkan `20`)*
* **Prompt:**
  > "Kerjakan Task T0.2.1 — Modul Auth MVVC & Root AppCoordinator. Implementasikan pemisahan MVVC penuh pada `modules/auth/` (`auth_state.py`, `auth_logic.py`, `auth_view.py`, `auth_coordinator.py`) untuk layar Login (pilihan cepat operator + password + Enter submit) dan fitur Ganti Operator cepat (Lock Screen). Buat `core/app_coordinator.py` dan `main.py` (< 20 baris, gunakan `ft.run(main)`) yang menampilkan kerangka 5 menu utama (`File`, `Master Data`, `Transaksi`, `Laporan`, `Settings` terkunci khusus Admin/Supervisor) serta mini-indikator berat di header. Pastikan `auth_view.py` tidak mengimpor SQLAlchemy."
* **Validation:**
  > "Lakukan test unit pada `auth_logic.py` dan `auth_coordinator.py` (login berhasil, password salah ditolak, pembatasan menu `Settings` untuk Operator biasa, serta aksi Lock Screen), verifikasi tidak ada API Flet 0.x, dan pastikan seluruh test PASS."

---

### Fase 1 — Koneksi Perangkat Keras & Settings

#### Task 1.1.1 — Modul Pembaca Serial Timbangan Asinkron (`ScaleReader`)
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Nonaktifkan `20`)*
* **Prompt:**
  > "Kerjakan Task T1.1.1 — Modul Pembaca Serial Timbangan Asinkron. Buat `hardware/serial_reader.py` yang mendukung koneksi RS232 (`pyserial`) dan mode Simulator, parser berbagai format indikator (`ST` stabil vs `US` bergerak), deteksi kestabilan pembacaan, dan pemulihan aman saat kabel terputus (`DISCONNECTED`). Hubungkan ke `core/app_coordinator.py` menggunakan background task Flet 1.x (`page.run_task` + `asyncio.to_thread`) dan pastikan koneksi serial ditutup bersih saat jendela aplikasi ditutup."
* **Validation:**
  > "Lakukan test unit `tests/unit/test_serial_parser.py` menggunakan mock serial untuk menguji string format `ST,GS,+0014520kg`, `US,NT,-0000010 kg`, data korup/kosong, timeout, dan disconnect tanpa crash. Pastikan seluruh test PASS."

#### Task 1.2.1 — Modul Settings MVVC (Port COM & Kalkulasi Toleransi 2 Lapis) & Menu File
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Nonaktifkan `20`)*
* **Prompt:**
  > "Kerjakan Task T1.2.1 — Modul Settings MVVC & Fitur Menu File. Bangun `modules/settings/` (`settings_state.py`, `settings_logic.py`, `settings_view.py`, `settings_coordinator.py`) khusus Admin/Supervisor untuk mengatur Port COM, Baudrate, dan 4 parameter kalkulasi otomatis: Jumlah Load Cell (pcs), Kapasitas per Load Cell (kg), Persentase Error (%), dan Minimal Muatan Diterima (kg) beserta kotak ringkasan read-only (`Ambang Batas Valid = Minimal Muatan + Margin Error`). Tambahkan fitur Backup Database SQLite satu klik dan Ganti Password pada menu `File`."
* **Validation:**
  > "Lakukan test unit pada `settings_logic.py` untuk memastikan rumus `Margin Error = Jumlah * Kapasitas * %Error` dan `Ambang Batas Valid` akurat menggunakan `Decimal`, uji fitur backup file `.db`, dan pastikan seluruh test PASS."

---

### Fase 2 — Master Data & Manajemen Kendaraan Hybrid

#### Task 2.1.1 — Modul Master Data MVVC & Input Kendaraan Hybrid
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Semua aktif)*
* **Prompt:**
  > "Kerjakan Task T2.1.1 — Modul Master Data MVVC & Komponen Kendaraan Hybrid. Tambahkan model `VehicleType` (Jenis Armada & rentang berat kosong standar), `Vehicle` (nomor polisi ternormalisasi kapital tanpa spasi/tanda baca & berat tara standar), `Partner` (Customer/Supplier), dan `Material` di `models/master.py` beserta migrasi Alembic. Bangun CRUD lengkap di `modules/master_data/` (`master_state.py`, `master_logic.py`, `master_view.py`, `master_coordinator.py`), serta fungsi helper Hybrid Auto-Suggest nomor polisi untuk layar transaksi."
* **Validation:**
  > "Lakukan test unit dan integrasi pada `master_logic.py` untuk menguji CRUD keempat entitas, normalisasi plat nomor (misal `L 1234 AB` dan `L-1234-AB` menjadi `L1234AB`), serta pencarian saran otomatis dari master maupun riwayat. Pastikan seluruh test PASS."

---

### Fase 3 — Inti Transaksi Penimbangan & Anti-Fraud

#### Task 3.1.1 — Modul Welcome Dashboard Real-Time (MVVC)
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Semua aktif)*
* **Prompt:**
  > "Kerjakan Task T3.1.1 — Modul Welcome Dashboard Real-Time MVVC. Bangun `modules/dashboard/` (`dashboard_state.py`, `dashboard_logic.py`, `dashboard_view.py`, `dashboard_coordinator.py`) yang menampilkan status koneksi timbangan, angka berat terkini, kartu ringkasan harian (jumlah antrean kendaraan `OPEN`, total tiket selesai `CLOSED`, total tonase bersih hari ini), serta tombol pintasan cepat (pintasan `F2`) menuju layar Transaksi."
* **Validation:**
  > "Lakukan test unit pada `dashboard_logic.py` untuk memverifikasi perhitungan statistik harian (memastikan tiket `VOID` dan `Zero-Net` tidak ikut terhitung ke total tonase barang) dan navigasi pintasan ke transaksi. Pastikan seluruh test PASS."

#### Task 3.2.1 — Modul Transaksi Timbang 1 (`OPEN`) & Timbang 2 (`CLOSED`) dengan Auto-Detect
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Semua aktif)*
* **Prompt:**
  > "Kerjakan Task T3.2.1 — Modul Transaksi Penimbangan 2 Tahap MVVC. Perbarui `models/transaction.py` (`WeighingTicket` dengan kolom `flow_type`, `is_zero_net`, `operator_in_id`, `operator_out_id`, `override_by`) beserta migrasi Alembic. Bangun `modules/weighing/` (`weighing_state.py`, `weighing_logic.py`, `weighing_view.py`, `weighing_coordinator.py`) untuk alur Timbang 1 (`OPEN`, anti double-open ticket, zero-return rule, stability check, opsi simpan ke Master) dan Timbang 2 (`CLOSED`, Live Preview Bruto/Tara/Netto, deteksi otomatis arah `IN`/`OUT`, serta peringatan selisih tara historis)."
* **Validation:**
  > "Lakukan test unit dan integrasi `tests/unit/test_weighing_logic.py` untuk skenario truk masuk kosong keluar muat (`OUT`), masuk muat keluar kosong (`IN`), penolakan tiket ganda `OPEN`, pelanggaran zero-return, dan peringatan selisih tara. Pastikan seluruh test PASS."

#### Task 3.3.1 — Validasi Toleransi 2 Lapis, Batal Muat (`Zero-Net`), & Otorisasi Supervisor (`Override` / `VOID`)
* **Rules Aktif (`disabled: false`):** `10_architecture_db.md`, `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Semua aktif)*
* **Prompt:**
  > "Kerjakan Task T3.3.1 — Validasi Toleransi 2 Lapis & Otorisasi Supervisor. Implementasikan pengecekan ambang batas selisih (`|W1 - W2| > Minimal Muatan + Margin Error Load Cell`) pada `weighing_logic.py` dan dialog konfirmasi pada `weighing_view.py` yang menawarkan opsi Tutup sebagai Batal Muat (`Zero-Net`) atau Otorisasi PIN Supervisor (`Override`). Tambahkan juga fitur Pembatalan Tiket (`VOID`) dengan wajib mengisi alasan dan verifikasi PIN Supervisor yang tercatat lengkap di `AuditLog`."
* **Validation:**
  > "Lakukan test E2E `tests/e2e/test_weighing_flow.py` untuk menguji penolakan selisih di bawah ambang batas, penutupan tiket sebagai `Zero-Net`, override sukses menggunakan PIN Supervisor valid vs penolakan PIN salah, serta immutability tiket `CLOSED`. Pastikan seluruh test PASS."

---

### Fase 4 — Pelaporan, Cetak Struk, & Pemaketan Aplikasi

#### Task 4.1.1 — Modul Laporan, Cetak Struk PDF, Ekspor Excel, & Build Desktop
* **Rules Aktif (`disabled: false`):** `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) *(Nonaktifkan `10_architecture_db.md`)*
* **Prompt:**
  > "Kerjakan Task T4.1.1 — Modul Pelaporan MVVC, Cetak Struk PDF, & Ekspor Excel. Bangun `modules/history/` (`history_state.py`, `history_logic.py`, `history_view.py`, `history_coordinator.py`) yang memisahkan fitur Riwayat & Cetak Ulang Struk Tiket PDF (mencantumkan penandaan jelas jika input manual, `Zero-Net`, atau `Override`) dengan Laporan Rekapitulasi (filter periode, material, relasi, status) beserta ekspor ke Excel (`.xlsx`) dan PDF. Siapkan juga konfigurasi build PyInstaller."
* **Validation:**
  > "Lakukan test unit pada generator PDF tiket dan ekspor Excel, jalankan `pytest --cov=modules --cov=hardware` untuk memastikan cakupan pengujian minimal 80% dan seluruh test PASS, serta verifikasi aplikasi berjalan normal tanpa regresi."