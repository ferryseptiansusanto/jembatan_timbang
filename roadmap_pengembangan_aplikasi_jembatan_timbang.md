# Roadmap Pengembangan Aplikasi Jembatan Timbang (Weighbridge)

Dokumen ini merupakan cetak biru (*blueprint*) fungsional dan peta jalan pengembangan aplikasi desktop **Jembatan Timbang** menggunakan **Python, Flet v1+, SQLite (WAL Mode), dan SQLAlchemy 2.0**, lengkap dengan panduan aktivasi `.clinerules/` di setiap tahapan.

---

## 1. Ringkasan Keputusan Desain & Spesifikasi Fungsional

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

## 2. Peta Jalan Pengembangan (Fase 0 – Fase 4)

| Fase | Fokus Utama | Epic & Task Utama | Kriteria Selesai (*Milestone*) |
| :--- | :--- | :--- | :--- |
| **Fase 0** | **Fondasi Proyek, DB, & Autentikasi** | **T0.1:** Setup struktur folder (`core/`, `hardware/`, `models/`, `modules/`), SQLite WAL mode, & Alembic.<br>**T0.2:** Model `User`, `ScaleConfig`, `AuditLog` + seeder akun Admin default.<br>**T0.3:** Layar Login (dropdown/autocomplete user + Enter submit) & kerangka navigasi 5 Menu Utama + mini-indikator berat di header. | Aplikasi Flet v1+ berjalan stabil, login berfungsi dengan hak akses peran, dan struktur menu utama siap digunakan. |
| **Fase 1** | **Koneksi Perangkat Keras & Settings** | **T1.1:** Modul `ScaleReader` asinkron (`RS232` + Simulator) dengan deteksi kestabilan (`ST`/`US`) & *zero-return*.<br>**T1.2:** Menu **Settings** (khusus Admin): Konfigurasi Port COM, Baudrate, dan 4 parameter kalkulasi otomatis *Margin Error Load Cell* + *Minimal Muatan*.<br>**T1.3:** Menu **File**: Backup database SQLite satu klik & fitur Ganti Operator cepat (*Lock Screen*). | Pembacaan berat real-time tampil mulus tanpa membekukan UI, dan ambang batas toleransi terhitung otomatis dari spesifikasi *load cell*. |
| **Fase 2** | **Master Data & Manajemen Kendaraan Hybrid** | **T2.1:** CRUD Master **Jenis Armada** (rentang berat kosong standar), **Relasi** (Customer/Supplier), dan **Material**.<br>**T2.2:** CRUD **Master Kendaraan** (No. Polisi ternormalisasi, berat tara standar) & komponen *Hybrid Auto-Suggest* untuk layar transaksi. | Operator dapat mencari kendaraan terdaftar secara instan maupun memproses truk vendor baru tanpa harus keluar dari layar transaksi. |
| **Fase 3** | **Inti Transaksi Penimbangan & Anti-Fraud** | **T3.1:** Layar **Welcome Dashboard** (status koneksi, ringkasan tiket hari ini, tombol cepat Transaksi).<br>**T3.2:** Alur **Timbang 1 (Masuk)** dengan validasi anti-tiket ganda `OPEN` dan simpan otomatis ke Master (opsional).<br>**T3.3:** Alur **Timbang 2 (Keluar)** dengan *Live Preview* Gross/Tara/Netto, deteksi arah barang (`IN`/`OUT`), dan peringatan selisih tara historis.<br>**T3.4:** Validasi ambang batas $(\text{Min Muatan} + \text{Margin Error})$, dialog **Batal Muat (`Zero-Net`)**, serta **Otorisasi PIN Supervisor** untuk override & pembatalan (`VOID`) tiket. | Seluruh siklus timbang 1 dan 2 berjalan akurat, aturan anti-fraud dan toleransi load cell aktif, serta jejak audit tercatat lengkap. |
| **Fase 4** | **Pelaporan, Cetak Struk, & Pemaketan** | **T4.1:** Cetak struk/tiket timbang ke **PDF / Printer** (termasuk penandaan khusus jika input manual, `Zero-Net`, atau override).<br>**T4.2:** Menu **Laporan**: Riwayat & Cetak Ulang Tiket, Rekapitulasi per Periode/Material/Relasi, serta Ekspor ke **Excel (`.xlsx`) & PDF**.<br>**T4.3:** Pengujian menyeluruh (*Pytest* coverage $\ge 80\%$) dan kompilasi menjadi aplikasi desktop siap instalasi (*PyInstaller*). | Aplikasi siap dioperasikan penuh di komputer pos jembatan timbang dengan dokumentasi dan skrip migrasi bersih. |

---

## 3. Matriks Aktivasi `.clinerules/` per Tahap Pengembangan

Seluruh *Core Rules* (`40_code_style.md`, `41_testing.md`, dan `50_cline_execution.md`) wajib tetap aktif (`disabled: false`) di seluruh tahap. Gunakan pengaturan berikut untuk *Domain & Architecture Rules*:

| Tahap Pengembangan | Rules Aktif (`disabled: false`) | Rules Nonaktif (`disabled: true`) |
| :--- | :--- | :--- |
| **Fase 0 — Fondasi & Auth** | `10_architecture_db.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) | `20_weighbridge_domain.md` |
| **Fase 1 — Hardware & Settings** | `10_architecture_db.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) | `20_weighbridge_domain.md` |
| **Fase 2 — Master Data Hybrid** | `10_architecture_db.md`, `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) | *Tidak ada (Semua aktif)* |
| **Fase 3 — Transaksi & Anti-Fraud** | `10_architecture_db.md`, `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) | *Tidak ada (Semua aktif)* |
| **Fase 4 — Laporan & Packaging** | `20_weighbridge_domain.md`, `30_flet_ui.md`, Core Rules (`40`, `41`, `50`) | `10_architecture_db.md` |