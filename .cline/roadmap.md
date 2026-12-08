# Roadmap Pengembangan Aplikasi Jembatan Timbang (Weighbridge Enterprise)

Dokumen ini merupakan cetak biru (*blueprint*) fungsional, arsitektur **MVVC (Model – View – ViewModel/State – Coordinator)**, dan panduan eksekusi bertahap untuk membangun aplikasi desktop **Jembatan Timbang Client-Server** menggunakan **Python >= 3.12, `uv`, Flet v1+, PostgreSQL, dan SQLAlchemy 2.0** bersama AI Coding Agent (**Cline**).

## Bagian I — Penjelasan Desain Sistem & Arsitektur

### 1. Ringkasan Keputusan Desain & Spesifikasi Fungsional

1. **Arsitektur Client-Server Terpusat (PostgreSQL + Shared Image Storage):**

   * Menggunakan **PostgreSQL** (`psycopg` v3) sebagai database terpusat agar PC Pos Timbang, PC Gudang, dan PC Finance dapat mengakses transaksi `OPEN`, riwayat `CLOSED`, dan laporan secara *real-time* tanpa risiko *database locked*.

   * Seluruh bukti foto (**Foto Surat Jalan** dan **CCTV Snapshot**) disimpan pada direktori jaringan/server terpusat (`base_image_url` / NAS / MinIO) dan dicatat di database sebagai **path URL relatif** (contoh: `2026/12/WB-20261207-0001_sj.jpg`).

2. **Autentikasi Pengguna & Hak Akses (*Role-Based Access*):**

   * Layar **Login** mendukung pemilihan cepat *Username / ID Operator* (*dropdown/autocomplete*) + input *Password/PIN* (`Enter` untuk masuk) guna mempercepat pergantian *shift*.

   * Pembagian peran: **Admin**, **Supervisor**, dan **Operator**. Menu `Settings` serta tindakan sensitif (`VOID`, *override* toleransi, input manual) terkunci khusus Admin/Supervisor.

   * Fitur **Ganti Operator / Lock Screen** cepat tanpa menutup aplikasi agar koneksi perangkat keras tetap aktif.

3. **Welcome Dashboard Real-Time:**

   * Menampilkan status koneksi indikator timbangan (*Connected / Disconnected*), status *Hardware Plugins* aktif, dan pembacaan berat terkini secara langsung.

   * Ringkasan harian: jumlah kendaraan di dalam area (`OPEN`), total transaksi selesai (`CLOSED`), dan akumulasi tonase bersih hari ini, dilengkapi pintasan cepat (`F2`) menuju layar Transaksi.

4. **Struktur 5 Menu Utama Desktop:**

   * **File:** Profil & Ganti Password, Ganti Operator / Lock Screen, Export Backup Data, Keluar Aplikasi.

   * **Master Data:** Kendaraan (No. Polisi & Berat Tara Standar), Jenis Armada (rentang berat kosong standar), Relasi (Customer/Supplier), dan Material/Barang.

   * **Transaksi:** Layar Penimbangan Masuk/Keluar (akses utama), Daftar Antrean Kendaraan (`OPEN`), dan Pembatalan/Void Tiket (khusus Supervisor).

   * **Laporan:** Riwayat, Pratinjau Foto (Surat Jalan & CCTV), & Cetak Ulang Struk/Tiket PDF, Rekapitulasi per Periode/Material/Relasi/Selisih DO, serta Ekspor ke Excel (`.xlsx`) dan PDF.

   * **Settings:** Konfigurasi Indikator Timbangan (Port COM, Baudrate, Toleransi Stabil), Kalibrasi & Ambang Batas Toleransi, Pengaturan **Hardware Plugins** (CCTV, Barrier Gate, RFID/ANPR), Pengaturan Kop Perusahaan & Path Penyimpanan Foto, serta Manajemen User.

5. **Manajemen Kendaraan Hybrid (*Flexible Lookup*):**

   * Kolom Nomor Polisi menggunakan input ketik bebas (*free-text*, otomatis huruf kapital & normalisasi spasi/tanda baca) agar truk vendor luar tetap dapat langsung diproses.

   * Dilengkapi *smart autocomplete* dari Master Kendaraan maupun riwayat transaksi, opsi centang *Simpan ke Master Data*, serta peringatan kuning (*soft warning*) jika berat kosong menyimpang jauh dari berat tara historis.

6. **Manajemen Selisih Surat Jalan (DO) & Bukti Foto:**

   * Mendukung pencatatan **Nomor Surat Jalan (`do_number`)**, **Berat Surat Jalan Pemasok (`supplier_weight`)**, dan unggah/ambil **Foto Surat Jalan (`do_photo_path`)** via `ft.FilePicker`.

   * Sistem otomatis menghitung **Selisih Muatan (`weight_variance = net_weight - supplier_weight`)** untuk memantau susut jalan (*shrinkage*).

7. **Auto-Detect Gross, Tara, Netto & Validasi Toleransi 2 Lapis:**

   * Penentuan otomatis saat **Timbang 2**: $\text{Gross} = \max(W_1, W_2)$, $\text{Tara} = \min(W_1, W_2)$, $\text{Netto} = \text{Gross} - \text{Tara}$, serta arah arus barang (`IN` jika $W_1 > W_2$, `OUT` jika $W_2 > W_1$).

   * Rumus toleransi 2 lapis:
     

     $$
     \text{Margin Error} = \text{Jumlah Load Cell} \times \text{Kapasitas per Unit} \times \%\text{Error}
     $$

     $$
     \text{Ambang Batas Selisih Valid} > \text{Minimal Muatan Diterima} + \text{Margin Error}
     $$

   * Selisih $\le$ ambang batas valid diarahkan ke opsi **Tutup sebagai Batal Muat (`Zero-Net`)** atau **Otorisasi PIN Supervisor (`Override`)**.

8. **Arsitektur Plugin Perangkat Keras Opsional (`hardware/plugins/`):**

   * Mendukung penambahan modul *plug-and-play* (dapat diaktifkan/dinonaktifkan per pos di menu `Settings`):

     * **IP Camera (CCTV Snapshot):** Menangkap foto otomatis saat Timbang 1 & Timbang 2 dan menyimpan path relatifnya (`cctv_in_path`, `cctv_out_path`).

     * **Palang Otomatis (Barrier Gate):** Membuka palang via Relay/Modbus/HTTP API setelah tiket berhasil disimpan.

     * **RFID / ANPR Reader:** Membaca kartu RFID atau kamera plat nomor untuk mengisi otomatis `plate_number` di layar penimbangan.

## 2. Arsitektur MVVC (`Model` – `View` – `ViewModel/State` – `Coordinator`)

Setiap modul fitur (`auth`, `dashboard`, `master_data`, `weighing`, `history`, `settings`) dipisahkan secara ketat sesuai `.cline/rules/02-architecture-mvvc.md`:

* **Model (`models/`):** Tabel SQLAlchemy 2.0 dan aturan integritas skema PostgreSQL.

* **State / ViewModel (`*_state.py`):** `@dataclass` murni menampung state reaktif UI (tanpa import `flet` maupun `sqlalchemy`).

* **Logic (`*_logic.py`):** Aturan bisnis murni, kalkulasi `Decimal`, penyimpanan file foto ke path relatif, dan transaksi database melalui `_mutate()` (bebas `flet`).

* **View (`*_view.py`):** Komponen UI Flet 1.x yang membaca `State` dan meneruskan aksi user ke `Coordinator` (bebas `sqlalchemy` dan rumus bisnis).

* **Coordinator (`*_coordinator.py`):** Pengendali alur yang menghubungkan `View`, `State`, `Logic`, `ScaleReader`, dan `HardwarePluginManager`.

## 3. Peta Jalan Pengembangan (Fase 0 – Fase 5)

| Fase | Fokus Utama | Modul & Komponen | Kriteria Selesai (*Milestone*) | 
| ----- | ----- | ----- | ----- | 
| **Fase 0** | **Fondasi Proyek, PostgreSQL, & Auth** | `core/`, `models/`, `modules/auth/` (MVVC) | Aplikasi Flet v1+ terhubung ke PostgreSQL, migrasi Alembic berjalan, login berbasis peran & 5 menu utama aktif. | 
| **Fase 1** | **Pembaca Serial & Settings Toleransi** | `hardware/serial_reader.py`, `modules/settings/` (MVVC), Menu `File` | Pembacaan berat *real-time* asinkron berjalan mulus, ambang batas toleransi terhitung otomatis, Lock Screen aktif. | 
| **Fase 2** | **Master Data & Kendaraan Hybrid** | `modules/master_data/` (MVVC) | CRUD Armada, Kendaraan, Relasi, Material berfungsi, serta *Hybrid Auto-Suggest* plat nomor siap di layar transaksi. | 
| **Fase 3** | **Inti Transaksi, Surat Jalan, & Anti-Fraud** | `modules/dashboard/`, `modules/weighing/` (MVVC) | Siklus Timbang 1 & 2, kalkulasi selisih DO, upload foto SJ (path URL), validasi 2 lapis, `Zero-Net`, & PIN Supervisor aktif. | 
| **Fase 4** | **Plugin Perangkat Keras Opsional** | `hardware/plugins/` (`cctv`, `gate`, `rfid_anpr`), update `Settings` & `Weighing` | Plugin CCTV Snapshot, Barrier Gate, dan RFID/ANPR berjalan asinkron dan dapat dinyalakan/dimatikan dari Settings. | 
| **Fase 5** | **Pelaporan, Pratinjau Foto, & Packaging** | `modules/history/` (MVVC), `PyInstaller` | Cetak struk PDF, pratinjau foto SJ & CCTV di riwayat, ekspor Excel, *coverage* $\ge 80\%$, dan build executable desktop. | 

## 4. Indikator Keberhasilan Sistem (*Definition of Done* Global)

1. **Kepatuhan MVVC:** Tidak ada file `*_view.py` yang mengimpor `sqlalchemy` atau menjalankan kalkulasi bisnis secara langsung, dan tidak ada `*_logic.py` yang mengimpor `flet`.

2. **Responsivitas UI & Ketahanan Hardware:** Pembacaan indikator serial dan seluruh *hardware plugin* (CCTV, Gate, RFID/ANPR) berjalan asinkron tanpa pernah menyebabkan aplikasi *freeze* atau *crash* saat perangkat terputus.

3. **Integritas Data & Audit:** Tidak ada tiket ganda `OPEN`, tiket `CLOSED` bersifat *immutable*, foto tersimpan sebagai path URL relatif yang valid, seluruh pengecualian tercatat di `AuditLog`, dan cakupan pengujian `pytest-cov` minimal **80%**.

## Bagian II — Panduan Eksekusi Bertahap di Cline (COA Rules)

### Pengaturan Rules di `.cline/rules/`

* **Core Rules Selalu Aktif (`disabled: false` di semua task):**

  * `00-stack-uv.md` (Runtime Python >=3.12, `uv`, & peta proyek MVVC)

  * `01-python-style.md` (PEP 8, type hints, logging, & error handling)

  * `02-architecture-mvvc.md` (Pemisahan Model-View-State-Coordinator & `_mutate()`)

  * `03-flet-ui.md` (Standar Flet >= 1.1.4 & async UI threading)

  * `04-sqlalchemy-core.md` (Standar ORM SQLAlchemy 2.0, `Decimal`, & Alembic)

  * `05-2-db-postgresql.md` (Konfigurasi PostgreSQL `psycopg` v3 & connection pool)

  * `06-testing-pytest.md` (Standar Pytest & target coverage >= 80%)

  * `50-1-cline-execution.md` (Protokol 1 task per sesi & format laporan wajib)

* **Rules Varian Database Nonaktif (`disabled: true`):**

  * `05-1-db-sqlite.md` (`disabled: true`)

  * `05-3-db-mysql.md` (`disabled: true`)

* **Domain Rules (Diaktifkan sesuai fase di bawah):**

  * `20-1-app-blueprint.md` (Desain 5 menu, 6 modul MVVC, peran, & skema model)

  * `20-2-weighbridge-domain.md` (Aturan bisnis timbang 2 tahap, DO/foto, toleransi 2 lapis, & anti-fraud)

  * `20-3-weighbridge-hardware.md` (RS232 serial & arsitektur Hardware Plugins)

### Fase 0 — Fondasi Proyek, PostgreSQL, & Autentikasi

#### Task 0.1.1 — Inisialisasi Proyek MVVC & Koneksi PostgreSQL

* **Rules Aktif (`disabled: false`):** Core Rules (`00-stack-uv.md`, `01-python-style.md`, `02-architecture-mvvc.md`, `03-flet-ui.md`, `04-sqlalchemy-core.md`, `05-2-db-postgresql.md`, `06-testing-pytest.md`, `50-1-cline-execution.md`) + `20-1-app-blueprint.md` *(Nonaktifkan `20-2-weighbridge-domain.md` & `20-3-weighbridge-hardware.md`)*

* **Prompt:**

  > "Kerjakan Task T0.1.1 — Inisialisasi Struktur Proyek MVVC & Koneksi PostgreSQL. Buat struktur direktori modular (`core/`, `hardware/plugins/`, `models/`, `modules/{auth,dashboard,weighing,master_data,history,settings}/`, `tests/{unit,integration,e2e}/`), konfigurasi `core/database.py` menggunakan SQLAlchemy 2.0 dan driver `psycopg` (PostgreSQL) dengan `pool_pre_ping=True`, buat `core/theme.py` serta `core/exceptions.py`, dan inisialisasi Alembic standar (`render_as_batch=False`). Ikuti `02-architecture-mvvc.md`, `05-2-db-postgresql.md`, dan `50-1-cline-execution.md`. Satu task saja."

* **Validation:**

  > "Lakukan test integrasi koneksi database (`tests/integration/test_db_setup.py`) terhadap database pengujian PostgreSQL untuk memverifikasi koneksi engine, jalankan `uv run alembic upgrade head` dan `uv run alembic downgrade base` tanpa error, dan pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-07) — struktur MVVC, `core/database.py` (psycopg v3 + pool 10/20 + `pre_ping`), `core/theme.py`, `core/exceptions.py`, Alembic standar (`render_as_batch=False`). Verifikasi terhadap PostgreSQL 18.6 `localhost:5432` berhasil: `alembic upgrade head` & `alembic downgrade base` exit 0, **80 test PASS** (67 unit + 13 integrasi) dengan coverage `core/` **100%**. Database terbuat: `jembatan_timbang` & `jembatan_timbang_test`.

#### Task 0.1.2 — Skema Model Inti & Seeder Pengguna Awal

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md` *(Nonaktifkan `20-2` & `20-3`)*

* **Prompt:**

  > "Kerjakan Task T0.1.2 — Skema Model Inti & Seeder Pengguna Awal. Buat `models/base.py` (`DeclarativeBase` & `AuditMixin`), `models/auth.py` (`User` dengan peran `ADMIN`, `SUPERVISOR`, `OPERATOR` serta hashing password/PIN), `models/master.py` (`ScaleConfig` dengan parameter COM port, 4 parameter kalibrasi load cell, `base_image_url`, serta konfigurasi enable/endpoint plugin CCTV, Gate, RFID/ANPR), dan `models/transaction.py` (`AuditLog`). Buat migrasi Alembic dan skrip seeder idempoten akun Admin default."

* **Validation:**

  > "Jalankan test unit dan integrasi pada `models/` untuk memverifikasi pembuatan user per peran, validasi hash password/PIN, penyimpanan nilai default `ScaleConfig`, dan constraint database PostgreSQL. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-07) — `models/base.py` (`DeclarativeBase` + naming convention + `AuditMixin`), `models/auth.py` (`User` + `UserRole` + helper `set_password`/`verify_pin`), `models/master.py` (`ScaleConfig` 16 kolom konfigurasi + 6 `CHECK` constraint), `models/transaction.py` (`AuditLog` dengan FK `SET NULL`), `core/security.py` (PBKDF2-HMAC-SHA256, 600 000 iterasi) dan `core/seeder.py` (idempoten). Revisi Alembic `ac8d5408c828` diterapkan ke `jembatan_timbang` & `jembatan_timbang_test` (`upgrade head` / `downgrade base` exit 0, `alembic check` tanpa drift), **187 test PASS** (132 unit + 55 integrasi) dengan coverage `core/` + `models/` **100%**, dan `uv run python -m core.seeder` terbukti idempoten (run kedua "tidak ada perubahan").

#### Task 0.2.1 — Modul Auth MVVC & Root AppCoordinator (5 Menu Utama)

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md` *(Nonaktifkan `20-2` & `20-3`)*

* **Prompt:**

  > "Kerjakan Task T0.2.1 — Modul Auth MVVC & Root AppCoordinator. Implementasikan pemisahan MVVC penuh pada `modules/auth/` (`auth_state.py`, `auth_logic.py`, `auth_view.py`, `auth_coordinator.py`) untuk layar Login (pilihan cepat operator + password + Enter submit) dan Lock Screen Ganti Operator cepat. Buat `core/app_coordinator.py` dan `main.py` (< 20 baris, `ft.run(main)`) dengan 5 menu utama (`File`, `Master Data`, `Transaksi`, `Laporan`, `Settings` terkunci khusus Admin/Supervisor) serta mini-indikator berat di header. Pastikan `auth_view.py` tidak mengimpor SQLAlchemy."

* **Validation:**

  > "Lakukan test unit pada `auth_logic.py` dan `auth_coordinator.py` (login valid/invalid, pembatasan menu `Settings` bagi Operator, dan aksi Lock Screen), verifikasi tidak ada API Flet 0.x, dan pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-08) — MVVC penuh pada `modules/auth/`: `auth_state.py` (`AuthState` + `OperatorOption`, murni dataclass tanpa `flet`/`sqlalchemy`), `auth_logic.py` (`AuthLogic` mewarisi `BaseLogic`, validasi kredensial, audit `LOGIN`/`LOGOUT`/`LOCK_SCREEN`), `auth_view.py` (login & lock screen Flet 1.x, quick pick operator + password + Enter submit, **tanpa import SQLAlchemy**), `auth_coordinator.py` (login/logout/lock asinkron via `page.run_task` + `asyncio.to_thread`). Shell baru: `core/app_coordinator.py` (header mini-indikator berat, 5 menu `File`/`Master Data`/`Transaksi`/`Laporan`/`Settings` dengan `Settings` terkunci bagi `OPERATOR`, popup File: Lock/Logout/Keluar, graceful shutdown), `core/permissions.py`, `core/shell_state.py`, `core/base_logic.py` (`_read`/`_mutate` + rollback & pesan Indonesia), dan `main.py` 17 baris dengan `ft.run(main)`. **394 test PASS** (326 unit+e2e + 68 integrasi) dengan coverage `core/` + `modules/` **100%**; `alembic check` tetap tanpa drift.

### Fase 1 — Pembaca Serial & Settings Toleransi

#### Task 1.1.1 — Modul Pembaca Serial Timbangan Asinkron (`ScaleReader`)

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-3-weighbridge-hardware.md` *(Nonaktifkan `20-2`)*

* **Prompt:**

  > "Kerjakan Task T1.1.1 — Modul Pembaca Serial Timbangan Asinkron. Buat `hardware/serial_reader.py` yang mendukung RS232 (`pyserial`) dan mode Simulator, parser berbagai format indikator (`ST` stabil vs `US` bergerak), deteksi kestabilan pembacaan, dan pemulihan aman saat `DISCONNECTED`. Hubungkan ke `core/app_coordinator.py` menggunakan background task Flet 1.x (`page.run_task` + `asyncio.to_thread`) serta pastikan port serial ditutup bersih saat jendela aplikasi ditutup."

* **Validation:**

  > "Jalankan test unit `tests/unit/test_serial_parser.py` menggunakan mock serial untuk menguji string format `ST,GS,+0014520kg`, `US,NT,-0000010 kg`, data korup/kosong, timeout, dan disconnect tanpa crash. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-08) — `hardware/serial_reader.py`: `parse_indicator_line` (format `ST,GS,+0014520kg` & `US,NT,-0000010 kg`, satuan kg/g/t, frame korup/kosong → `None`), `StabilityDetector` (flag `ST` stabil vs `US` bergerak), `SimulatorSource` (mode simulator tanpa perangkat), `ScaleReaderConfig.from_settings()` (env `SCALE_*`) dan `ScaleReader` (pyserial + auto-reconnect, `DISCONNECTED` tanpa crash). Terpasang di `core/app_coordinator.py` via `start_scale_reader()` / `stop_scale_reader()` (`page.run_task` + `asyncio.to_thread`, idempoten, port ditutup bersih saat jendela ditutup) dan dipanggil dari `main.py`. **75 test PASS** (`tests/unit/test_hardware_serial_reader.py` 56 + `tests/unit/test_core_app_coordinator_scale.py` 19); nama file test mengikuti `test_hardware_serial_reader.py` (bukan `test_serial_parser.py`).

#### Task 1.2.1 — Modul Settings MVVC & Menu File

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-2-weighbridge-domain.md` *(Nonaktifkan `20-3`)*

* **Prompt:**

  > "Kerjakan Task T1.2.1 — Modul Settings MVVC & Fitur Menu File. Bangun `modules/settings/` (`settings_state.py`, `settings_logic.py`, `settings_view.py`, `settings_coordinator.py`) khusus Admin/Supervisor untuk mengatur Port COM, Baudrate, `base_image_url`, dan 4 parameter kalkulasi otomatis (`Jumlah Load Cell`, `Kapasitas per Unit`, `%Error`, `Minimal Muatan Diterima`) beserta kotak ringkasan read-only `Ambang Batas Valid`. Tambahkan fitur Ganti Password dan Export Backup pada menu `File`."

* **Validation:**

  > "Lakukan test unit pada `settings_logic.py` untuk memastikan rumus `Margin Error = Jumlah * Kapasitas * %Error` dan `Ambang Batas Valid` akurat menggunakan `Decimal`. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-08) — MVVC penuh `modules/settings/`: `settings_state.py` (dataclass murni tanpa `flet`/`sqlalchemy`, form get/set, ringkasan `Ambang Batas Valid`, state dialog password), `settings_logic.py` (`Decimal` `calculate_margin_error_kg` / `calculate_valid_threshold_kg`, `load_config`, `save_settings` + audit `UPDATE_SETTINGS`, `export_backup`, `change_password` + audit `CHANGE_PASSWORD`), `settings_view.py` (Flet 1.x, **tanpa** `sqlalchemy` dan tanpa rumus bisnis) dan `settings_coordinator.py` (`page.run_task` + `asyncio.to_thread`, guard peran Admin/Supervisor). Menu `File`: **Ganti Password** & **Export Backup** melalui `add_file_action_handler` + `register_menu_view` di `core/app_coordinator.py`; pendukung: `core/shell_state.py` (`user_id`), `core/exceptions.py` (`BackupError`), `core/config.py` (`backup_dir`), `main.py` (21 baris). **643 test PASS**; coverage `settings_state`/`settings_view` **100%**, `settings_logic` **98%**, `settings_coordinator` **93%**, `core/` **100%**; seluruh baris ≤ 88 kolom. *Catatan deviasi:* backup diekspor sebagai **dump JSON** (bukan salinan file `.db`) karena backend aktif PostgreSQL (`05-2-db-postgresql.md`), tersimpan di `BACKUP_DIR` (default `<proyek>/backups`) dan sudah didokumentasikan pada `README.md` + `.env.example`.

### Fase 2 — Master Data & Kendaraan Hybrid

#### Task 2.1.1 — Modul Master Data MVVC & Kendaraan Hybrid

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-2-weighbridge-domain.md` *(Nonaktifkan `20-3`)*

* **Prompt:**

  > "Kerjakan Task T2.1.1 — Modul Master Data MVVC & Komponen Kendaraan Hybrid. Tambahkan model `VehicleType` (Jenis Armada & rentang berat kosong standar), `Vehicle` (nomor polisi ternormalisasi kapital tanpa spasi/tanda baca & berat tara standar), `Partner` (Customer/Supplier), dan `Material` di `models/master.py` beserta migrasi Alembic. Bangun CRUD lengkap di `modules/master_data/` (`master_state.py`, `master_logic.py`, `master_view.py`, `master_coordinator.py`), serta fungsi helper Hybrid Auto-Suggest nomor polisi untuk layar transaksi."

* **Validation:**

  > "Lakukan test unit dan integrasi pada `master_logic.py` untuk menguji CRUD keempat entitas, normalisasi plat nomor (`L 1234 AB` dan `L-1234-AB` menjadi `L1234AB`), serta pencarian saran otomatis dari master maupun riwayat. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-08) — Skema master data di `models/master.py` (`VehicleType` + 3 `CHECK` rentang tara, `Partner` dengan `PartnerType` (`VARCHAR(20)` + `CHECK`, `native_enum=False`), `Vehicle` (`plate_number` unik + `CHECK` plat ternormalisasi, FK `ondelete="SET NULL"`), `Material`) beserta migrasi Alembic `20261208_a869e0ad074a_create_master_data_tables.py` (`upgrade()`/`downgrade()` valid, `revises ac8d5408c828`). MVVC penuh `modules/master_data/`: `master_state.py` (dataclass murni tanpa `flet`/`sqlalchemy`), `master_logic.py` (`normalize_plate_number` → `L 1234 AB`/`L-1234-AB` = `L1234AB`, validator per entitas, `Decimal` untuk seluruh berat, CRUD via `_mutate()`, audit `CREATE/UPDATE/DELETE_MASTER_DATA`, `find_vehicle` & `suggest_plate_numbers` untuk *Hybrid Auto-Suggest*), `master_view.py` (Flet 1.x, tanpa `sqlalchemy`), `master_coordinator.py` (`page.run_task` + `asyncio.to_thread`, hapus khusus Admin/Supervisor) dan registrasinya di `main.py`. **740 test PASS**; coverage `modules/master_data` **96%**; seluruh baris ≤ 88 kolom. *Catatan:* saran plat dari riwayat transaksi dijaga guard `Base.metadata` sampai `weighing_tickets` ada (Fase 3).

### Fase 3 — Inti Transaksi, Surat Jalan (DO), & Anti-Fraud

#### Task 3.1.1 — Modul Welcome Dashboard Real-Time (MVVC)

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-2-weighbridge-domain.md` *(Nonaktifkan `20-3`)*

* **Prompt:**

  > "Kerjakan Task T3.1.1 — Modul Welcome Dashboard Real-Time MVVC. Bangun `modules/dashboard/` (`dashboard_state.py`, `dashboard_logic.py`, `dashboard_view.py`, `dashboard_coordinator.py`) yang menampilkan status koneksi timbangan, status plugin aktif, angka berat terkini, kartu ringkasan harian (`OPEN`, `CLOSED`, total tonase bersih hari ini), dan tombol pintasan cepat (`F2`) menuju layar Transaksi."

* **Validation:**

  > "Lakukan test unit pada `dashboard_logic.py` untuk memverifikasi perhitungan statistik harian (memastikan tiket `VOID` dan `Zero-Net` tidak ikut terhitung ke total tonase barang) dan navigasi pintasan ke transaksi. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-08) — MVVC penuh `modules/dashboard/`: `dashboard_state.py` (dataclass murni tanpa `flet`/`sqlalchemy`: `apply_scale`, `sync_session`, `set_plugins`/`set_summary`, `signature()` sebagai gerbang repaint, `kg_to_ton`/`format_tonnage` dengan pemisah Indonesia), `dashboard_logic.py` (`summarize_tickets` mengecualikan `VOID` + `is_zero_net` dari tonase, `build_plugin_statuses`, `load_daily_summary(day)`/`load_plugin_statuses()` lewat `_read()` yang mengubah `SQLAlchemyError` menjadi `DatabaseError`, `refresh`, `shortcut_target` → `permissions.MENU_TRANSAKSI`, guard `Base.metadata` untuk `weighing_tickets` yang baru ada di T3.2.1), `dashboard_view.py` (Flet 1.x, tanpa `sqlalchemy`/rumus bisnis, tanpa `update()` di `__init__`) dan `dashboard_coordinator.py` (`set_home_view` + `add_close_handler`, `_live_loop` 0,25 s dengan refresh ringkasan tiap 120 poll, `asyncio.to_thread` untuk agregasi DB, `F2` via `page.on_keyboard_event`); registrasi `DashboardCoordinator(app).start()` sebelum `AuthCoordinator` di `main.py` (25 baris). **103 test PASS** (`test_dashboard_logic.py` 64, `test_dashboard_coordinator.py` 23, `test_dashboard_view.py` 16) dari total **844 test PASS**; coverage `modules/dashboard` **100%** (state/logic/view/coordinator); seluruh baris ≤ 88 kolom. *Catatan deviasi:* `weighing_tickets` belum ada sehingga test menyuntikkan tabel sintetis via argumen `ticket_table` pada `DashboardLogic` (bukan mutasi `Base.metadata`); test `DashboardState` diletakkan di `test_dashboard_logic.py` (tidak ada file `test_dashboard_state.py`).

#### Task 3.2.1 — Modul Transaksi Timbang 1 & 2, Surat Jalan (DO), & Foto Dokumen

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-2-weighbridge-domain.md` *(Nonaktifkan `20-3`)*

* **Prompt:**

  > "Kerjakan Task T3.2.1 — Modul Transaksi Penimbangan 2 Tahap & Surat Jalan MVVC. Perbarui `models/transaction.py` (`WeighingTicket` dengan kolom `flow_type`, `is_zero_net`, `do_number`, `supplier_weight`, `weight_variance`, `do_photo_path`, `cctv_in_path`, `cctv_out_path`, `operator_in_id`, `operator_out_id`, `override_by`) beserta migrasi Alembic. Bangun `modules/weighing/` (`weighing_state.py`, `weighing_logic.py`, `weighing_view.py`, `weighing_coordinator.py`) untuk Timbang 1 (`OPEN`), Timbang 2 (`CLOSED`), Live Preview Bruto/Tara/Netto & Selisih DO, deteksi otomatis arah `IN`/`OUT`, peringatan selisih tara historis, serta unggah foto Surat Jalan via `ft.FilePicker` yang disimpan sebagai path URL relatif."

* **Validation:**

  > "Jalankan `tests/unit/test_weighing_logic.py` untuk skenario `IN`/`OUT`, kalkulasi selisih DO (`weight_variance`), penyimpanan path foto relatif, anti double-open ticket, dan zero-return rule. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-08) — Skema `weighing_tickets` di `models/transaction.py`
  (`do_number`, `supplier_weight`, `weight_variance`, `do_photo_path`, `cctv_in_path`,
  `cctv_out_path`, `flow_type`, `is_zero_net`, `operator_in_id`, `operator_out_id`,
  `override_by`, seluruh berat `Numeric(12,2)`) + migrasi Alembic
  `alembic/versions/20261208_c3d4e5f6a7b8_create_weighing_tickets.py` (partial unique index
  `uq_weighing_tickets_open_plate`, enum `native_enum=False` agar `downgrade()` bersih). Migrasi
  sudah diterapkan ke `jembatan_timbang` (`alembic upgrade head` → `c3d4e5f6a7b8`, `alembic check`
  tanpa drift, tabel `weighing_tickets` terverifikasi lewat `information_schema`).
  MVVC penuh `modules/weighing/`: `weighing_state.py` (dataclass murni tanpa `flet`/`sqlalchemy`:
  `apply_scale`/`sync_session`/`set_field`/`set_photo`/`apply_stage_1_saved`/`apply_ticket_closed`,
  `stage_label`, `can_start`/`can_close`, `zero_band_hint`, `signature()` sebagai gerbang repaint),
  `weighing_logic.py` (`detect_flow_type`, `compute_preview` untuk Bruto/Tara/Netto + `weight_variance`,
  `build_tare_warning`, `store_photo` yang menyalin file ke `base_image_url` dan menyimpan path relatif
  `YYYY/MM/...`, `register_stage_1` (`OPEN`) dengan anti double-open + `_next_daily_sequence`
  `WB-YYYYMMDD-XXXX`, `update_live_preview`, `close_stage_2` (`CLOSED`), `AuditLog` untuk
  `ACTION_CREATE_TICKET`/`ACTION_CLOSE_TICKET`), `weighing_view.py` (Flet 1.x murni: kartu tahap, form,
  foto Surat Jalan, indikator, pratinjau Timbang 2, antrean `OPEN`; tanpa `sqlalchemy`, tanpa rumus
  bisnis, tanpa `update()` di `__init__`) dan `weighing_coordinator.py` (registrasi
  `permissions.MENU_TRANSAKSI` + `add_close_handler`, `_live_loop` 0,25 s dengan `asyncio.to_thread`,
  `perform_initial_load`/`perform_refresh_queue`, `pick_photo` lewat properti `ft.FilePicker` lazy,
  `perform_*` asinkron agar UI tidak blocking); registrasi `WeighingCoordinator(app).start()` di
  `main.py`. **176 test PASS** untuk modul weighing (`test_weighing_state.py` 50,
  `test_weighing_logic.py` 34, `test_weighing_logic_db.py` 38, `test_weighing_coordinator.py` 37,
  `test_weighing_view.py` 17) dari total **1021 test PASS**; coverage `modules/weighing` **99%**
  (state 100%, logic 99%, coordinator 100%, view 100%); seluruh baris ≤ 88 kolom. *Catatan deviasi:*
  file test dipecah menjadi `test_weighing_logic.py` (fungsi murni), `test_weighing_logic_db.py`
  (SQLite in-memory `StaticPool`), `test_weighing_state.py`, `test_weighing_coordinator.py`, dan
  `test_weighing_view.py`; dua baris `weighing_logic.py` (245 batas `supplier_weight`, 795 batas
  9.999 tiket/hari) tetap tanpa test karena praktis tidak tercapai (`parse_weight_text` sudah
  menolak lebih dulu dan batas harian butuh 9.999 baris data); snapshot CCTV
  (`cctv_in_path`/`cctv_out_path`) baru tersedia kolomnya (pemicu plugin di T4.1.1), sedangkan
  `Zero-Net`/`Override` PIN dan `VOID` tetap milik T3.3.1; `ruff` belum ada di dependency group
  sehingga gate kualitas dijalankan lewat `uv run pytest` + pemeriksaan manual panjang baris.

#### Task 3.3.1 — Validasi Toleransi 2 Lapis, Batal Muat (`Zero-Net`), & Otorisasi Supervisor

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-2-weighbridge-domain.md` *(Nonaktifkan `20-3`)*

* **Prompt:**

  > "Kerjakan Task T3.3.1 — Validasi Toleransi 2 Lapis & Otorisasi Supervisor. Implementasikan pengecekan ambang batas selisih (`|W1 - W2| > Minimal Muatan + Margin Error Load Cell`) pada `weighing_logic.py` dan dialog konfirmasi pada `weighing_view.py` untuk opsi Tutup sebagai Batal Muat (`Zero-Net`) atau Otorisasi PIN Supervisor (`Override`), serta fitur Pembatalan Tiket (`VOID`) wajib alasan + PIN Supervisor yang tercatat lengkap di `AuditLog`."

* **Validation:**

  > "Jalankan `tests/e2e/test_weighing_flow.py` untuk menguji penolakan selisih kecil, penutupan `Zero-Net`, override PIN Supervisor valid vs invalid, dan immutability tiket `CLOSED`. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-08) — `weighing_logic.py` (`_ensure_threshold_pass` + `WeightThreshold`
  dua lapis, `close_stage_2(zero_net=True|supervisor_pin=...)`, `void_ticket` alasan+PIN dengan
  `AuditLog` `ACTION_ZERO_NET_TICKET`/`ACTION_OVERRIDE_TICKET`/`ACTION_VOID_TICKET`) dan
  `weighing_view.py` (dialog toleransi `zero_net_button`/`override_button`/`close_pin_field` serta
  dialog `VOID` `void_reason_field`/`void_pin_field`/`void_submit_button`) — tanpa perubahan skema,
  sehingga tidak ada migrasi Alembic baru. **1089 test PASS** (210 test pada berkas weighing);
  coverage `modules/weighing` **99%** (`coordinator`/`state`/`view` 100%, `logic` 97%); seluruh
  baris ≤ 88 kolom. *Catatan:* `tests/e2e/test_weighing_flow.py` memakai SQLite in-memory
  `StaticPool` + `check_same_thread=False` karena Logic dieksekusi via `asyncio.to_thread`;
  `ruff` belum terpasang di dependency group sehingga pemeriksaan lint hanya manual.

### Fase 4 — Plugin Perangkat Keras Opsional

#### Task 4.1.1 — Arsitektur Plugin Hardware (`CCTV Snapshot`, `Barrier Gate`, `RFID/ANPR`)

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-3-weighbridge-hardware.md` *(Nonaktifkan `20-2`)*

* **Prompt:**

  > "Kerjakan Task T4.1.1 — Arsitektur Plugin Perangkat Keras Opsional. Buat antarmuka abstrak `BaseHardwarePlugin` dan `HardwarePluginManager` di `hardware/plugins/base.py`, serta implementasi 3 plugin opsional: `cctv_plugin.py` (ambil snapshot HTTP/RTSP saat Timbang 1 & 2 dan simpan path URL relatifnya), `gate_plugin.py` (buka palang via HTTP/Modbus/Relay setelah tiket tersimpan), dan `rfid_anpr_plugin.py` (auto-fill plat nomor dari RFID/ANPR). Hubungkan pengaturan enable/endpoint plugin ke `modules/settings/` dan eksekusi asinkronnya ke `weighing_coordinator.py`."

* **Validation:**

  > "Jalankan `tests/unit/test_hardware_plugins.py` menggunakan mock HTTP/Socket untuk memastikan ketiga plugin bekerja saat diaktifkan, otomatis dilewati saat dinonaktifkan, dan kegagalan perangkat tidak menggagalkan transaksi timbang. Pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-09) — `hardware/plugins/base.py` (`BaseHardwarePlugin`,
  `HardwarePluginManager.apply_config/start/stop`, `PluginRequest`/`PluginOutcome`,
  `STAGE_LABELS`), `cctv_plugin.py` (snapshot HTTP -> path relatif `YYYY/MM/WB-..._in.jpg`),
  `gate_plugin.py` (pemicu buka palang HTTP) dan `rfid_anpr_plugin.py` (auto-fill plat nomor);
  integrasi `weighing_coordinator.py` (`start_plugins`/`stop_plugins`,
  `perform_plate_detection`, `_run_saved_plugins`/`_capture_snapshot`/`_store_snapshot`/
  `_open_gate` yang hanya menulis `state.plugin_notice` sehingga tiket tetap tersimpan) serta
  `weighing_logic.py` (`read_plugin_config` + `PLUGIN_CONFIG_COLUMNS`, `attach_cctv_snapshot`
  dengan validasi path relatif); kolom plugin sudah tersedia pada migrasi
  `20261207_ac8d5408c828` sehingga tidak ada migrasi baru. **1164 test PASS** (189 pada tiga
  berkas terkait: `test_hardware_plugins.py` 48, `test_weighing_logic_db.py` 67,
  `test_weighing_coordinator.py` 74); coverage `hardware/plugins` **100%** dan
  `modules/weighing` **99%**; seluruh baris kode ≤ 88 kolom (satu-satunya baris coordinator yang
  belum tercakup adalah `except ValueError` defensif di `perform_plate_detection`).
  *Catatan:* migrasi duplikat `20261209_e5f6a7b8c9d0_add_hardware_plugin_columns.py` dihapus
  karena kolomnya sudah dibuat di `20261207_ac8d5408c828`; label tahap pada notice coordinator
  memakai `STAGE_LABELS` milik `weighing_state.py`; `ruff` belum terpasang sehingga pemeriksaan
  lint tetap manual.

### Fase 5 — Pelaporan, Pratinjau Foto, & Pemaketan Desktop

#### Task 5.1.1 — Modul Laporan, Pratinjau Foto, Struk PDF, Ekspor Excel, & Build Desktop

* **Rules Aktif (`disabled: false`):** Core Rules (`00`–`04`, `05-2`, `06`, `50-1`) + `20-1-app-blueprint.md`, `20-2-weighbridge-domain.md` *(Nonaktifkan `20-3`)*

* **Prompt:**

  > "Kerjakan Task T5.1.1 — Modul Pelaporan MVVC, Pratinjau Foto, Struk PDF, & Ekspor Excel. Bangun `modules/history/` (`history_state.py`, `history_logic.py`, `history_view.py`, `history_coordinator.py`) yang menyediakan Riwayat & Cetak Ulang Struk Tiket PDF (mencantumkan nomor DO, selisih DO, serta penandaan manual/`Zero-Net`/`Override`), modal pratinjau foto Surat Jalan dan CCTV dari path URL, serta Laporan Rekapitulasi dengan ekspor Excel (`.xlsx`) dan PDF. Siapkan konfigurasi build PyInstaller dan verifikasi coverage >= 80%."

* **Validation:**

  > "Jalankan unit test generator PDF/Excel, jalankan `uv run pytest --cov=modules --cov=hardware` (coverage >= 80%), dan pastikan seluruh test PASS."

* **Status:** ✅ DONE (2026-12-09) — `modules/history/` lengkap: `history_state.py`
  (`HistoryState` + `TicketFilter`/`TicketRow`/`PhotoPreview`/`RecapRow`/`RecapSummary`/
  `ReceiptData`, formatter `format_weight`/`format_variance`/`format_moment`),
  `history_logic.py` (`HistoryLogic(BaseLogic)`: `load_reference_data`, `build_filter`,
  `refresh_tickets`/`refresh_recap`/`refresh`, filter plat/status/relasi/
  material/periode, `preview_photo` dengan resolusi `BASE_IMAGE_URL`,
  `reprint_receipt` + `AuditLog`, `export_recap`, serta helper murni
  `build_ticket_row`/`build_receipt`/`build_recap_summary`),
  `history_reports.py` (`build_receipt_lines`, `write_receipt_pdf` ReportLab
  bertanda `Zero-Net`/manual/override, `write_recap_xlsx` openpyxl,
  `write_recap_pdf`), `history_view.py`, dan `history_coordinator.py`
  (`perform_reprint`/`perform_preview_photo`/`perform_export`/`perform_change_group`
  via `asyncio.to_thread`); `main.py` mendaftarkan `HistoryCoordinator`. Build desktop
  lewat `jembatantimbang.spec` (one-folder, `console=False`, datas `.env.example` +
  `alembic`, bundle `flet_desktop`, hidden import `openpyxl.cell._writer`,
  `reportlab.pdfbase._fontdata`, `psycopg_binary`).
  **1357 test PASS**; coverage `modules/history` **97%** (coordinator 99%, logic 98%,
  reports 99%, state 99%, view 88%); total `modules`+`hardware` **98%**; seluruh baris
  ≤ 88 kolom. Build `uv run pyinstaller jembatantimbang.spec` **berhasil** (one-folder
  61 MB; `modules.history.*`, 176 modul `openpyxl`, dan 97 modul `reportlab`
  terverifikasi ada di dalam arsip PYZ executable). *Catatan:* `ruff` belum
  terpasang sehingga lint diperiksa manual; `tests/unit/test_packaging_spec.py`
  memvalidasi spec secara statis dan eksekusi stub; `.env` tidak pernah dibundel
  dan harus disalin ke `_internal\\.env` pada PC operator (atau memakai variabel
  environment OS).
