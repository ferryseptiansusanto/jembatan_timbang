# 20-1 — Weighbridge Application Blueprint (Menu, Modules, & Models)

## Arsitektur Deployment & Penyimpanan Aset

- **Client-Server PostgreSQL:** Aplikasi dijalankan secara terdistribusi pada PC Pos Timbang, PC Gudang, dan PC Finance yang terhubung ke satu server **PostgreSQL** terpusat.
- **Penyimpanan Foto Berbasis Path URL:** Seluruh bukti visual (**Foto Surat Jalan** dan **Snapshot CCTV**) disimpan pada direktori penyimpanan file bersama (`BASE_IMAGE_URL`) dan dicatat di database sebagai **path relatif** (contoh: `2026/12/WB-20261207-0001_sj.jpg`), bukan file biner BLOB.

## Struktur 5 Menu Utama & Hak Akses Peran

| Menu Utama | Sub-Menu & Fitur | Hak Akses |
| :--- | :--- | :--- |
| **File** | Profil & Ganti Password, Ganti Operator / Lock Screen (tanpa memutus port serial), Export Backup Data, Keluar Aplikasi | Semua Peran |
| **Master Data** | Kendaraan (No. Polisi & Berat Tara Standar), Jenis Armada (rentang berat kosong standar), Relasi (Customer/Supplier), Material/Barang | Semua Peran (Hapus: Admin/Supervisor) |
| **Transaksi** | Penimbangan Masuk/Keluar (layar utama, pintasan `F2`), Daftar Antrean Kendaraan (`OPEN`), Pembatalan / Void Tiket | Penimbangan: Semua<br>Void Tiket: Admin/Supervisor |
| **Laporan** | Riwayat & Cetak Ulang Struk Tiket PDF, Pratinjau Foto Surat Jalan & CCTV, Rekapitulasi per Periode/Material/Relasi/Selisih DO, Ekspor Excel (`.xlsx`) & PDF | Semua Peran |
| **Settings** | Konfigurasi Indikator Timbangan (COM Port, Baudrate, Toleransi Stabil), Kalibrasi & Toleransi 2 Lapis Load Cell, Pengaturan **Hardware Plugins** (CCTV, Barrier Gate, RFID/ANPR), Pengaturan Kop Perusahaan & `BASE_IMAGE_URL`, Manajemen User | **Terkunci Khusus Admin / Supervisor** |

## Peta 6 Modul Fitur MVVC (`modules/`)

Setiap modul wajib memiliki file `*_state.py`, `*_logic.py`, `*_view.py`, dan `*_coordinator.py`:
1. `modules/auth/` — Layar Login (pilih cepat operator + Enter submit) & Lock Screen ganti shift.
2. `modules/dashboard/` — Welcome Dashboard real-time (status indikator, status plugin aktif, ringkasan `OPEN`/`CLOSED`/tonase hari ini, pintasan `F2`).
3. `modules/master_data/` — CRUD Jenis Armada, Kendaraan, Relasi, Material, serta helper *Hybrid Auto-Suggest* plat nomor.
4. `modules/weighing/` — Siklus penimbangan 2 tahap (`OPEN` -> `CLOSED`), input Surat Jalan (DO) & foto dokumen, pemicu plugin CCTV & Barrier Gate, serta dialog validasi toleransi & otorisasi PIN.
5. `modules/history/` — Riwayat tiket, penampil pratinjau foto dari `BASE_IMAGE_URL` + path relatif, cetak struk PDF, & ekspor laporan Excel/PDF.
6. `modules/settings/` — Konfigurasi port serial, rumus toleransi *load cell*, pengaturan plugin perangkat keras, dan manajemen pengguna.

## Skema Inti Model Database (`models/`)

- `models/auth.py`: `User` (`id`, `username`, `full_name`, `password_hash`, `pin_hash`, `role`: `ADMIN`/`SUPERVISOR`/`OPERATOR`, `is_active`).
- `models/master.py`:
  - `ScaleConfig`: `com_port`, `baudrate`, `zero_band_kg`, `stability_tolerance_kg`, `loadcell_count`, `loadcell_capacity_kg`, `loadcell_error_percent`, `min_net_weight_kg`, `base_image_url`, `cctv_enabled`, `gate_enabled`, `gate_endpoint_url`, `rfid_anpr_enabled`, `rfid_anpr_endpoint`. `cctv_enabled` hanyalah **saklar induk** plugin kamera; URL kamera tidak lagi disimpan di sini.
  - `Camera`: `code` (unik, misal `CAM-SJ`), `name`, `role` (`PLATE`/`LOAD`/`DO`, unik), `trigger_stage` (`IN`/`OUT`/`BOTH`), `source` (URL HTTP snapshot / RTSP / `webcam:<index>`), `is_enabled`, `sort_order`, `capture_width`, `capture_height`, `jpeg_quality`, `rotation_degrees`, `flip_horizontal`, `flip_vertical`, `timeout_s`.
  - `VehicleType`: `name`, `min_tare_kg`, `max_tare_kg`.
  - `Vehicle`: `plate_number` (unik, kapital tanpa spasi/tanda baca), `vehicle_type_id`, `standard_tare_kg`, `default_partner_id`.
  - `Partner`: `code`, `name`, `partner_type` (`CUSTOMER`/`SUPPLIER`/`BOTH`), `address`.
  - `Material`: `code`, `name`, `unit`.
- `models/transaction.py`:
  - `WeighingTicket`: `ticket_no`, `plate_number`, `driver_name`, `partner_id`, `material_id`, `do_number`, `supplier_weight`, `weight_variance`, `weight_1`, `time_1`, `weight_2`, `time_2`, `gross_weight`, `tare_weight`, `net_weight`, `flow_type` (`IN`/`OUT`/`ZERO_NET`), `status` (`OPEN`/`CLOSED`/`VOID`), `is_zero_net`, `is_manual_weight`, `operator_in_id`, `operator_out_id`, `override_by`, `void_reason`. Kolom path foto (`do_photo_path`, `cctv_in_path`, `cctv_out_path`) **sudah dihapus**.
  - `TicketPhoto`: `ticket_id` (FK `CASCADE`), `stage` (`IN`/`OUT`), `role` (`PLATE`/`LOAD`/`DO`), `source` (`CAMERA`/`UPLOAD`), `camera_id` (FK `SET NULL`), `path` (relatif `BASE_IMAGE_URL`), `captured_at`, `created_by_id`. Unik per slot (`ticket_id`, `stage`, `role`, `source`); satu tiket normal memiliki **5 baris**: PLATE/IN, LOAD/IN, DO/IN, PLATE/OUT, LOAD/OUT.
  - `AuditLog`: `user_id`, `action`, `target_table`, `target_id`, `details`, `created_at`.
