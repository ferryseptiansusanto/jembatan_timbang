# Jembatan Timbang (Weighbridge Enterprise)

Aplikasi desktop **Jembatan Timbang** untuk pencatatan timbang truk secara
*client-server*: PC Pos Timbang, PC Gudang, dan PC Finance terhubung ke satu
server **PostgreSQL** terpusat. Seluruh foto bukti (Surat Jalan & snapshot CCTV)
disimpan sebagai **path relatif** pada penyimpanan file bersama, bukan BLOB.

| Komponen | Teknologi |
| --- | --- |
| Runtime | Python >= 3.12 |
| Package manager | `uv` |
| UI Desktop | Flet >= 1.1.4 (Material 3) |
| ORM & Migrasi | SQLAlchemy 2.0 (`Mapped`/`mapped_column`) + Alembic |
| Database | PostgreSQL dengan driver `psycopg` v3 |
| Testing | `pytest`, `pytest-cov`, `pytest-mock` |

Arsitektur aplikasi mengikuti pola **MVVC** (`Model` – `View` – `ViewModel/State` –
`Coordinator`). Aturan lengkap ada di `.cline/rules/` dan roadmap pengerjaan di
`.cline/roadmap.md`.

## 1. Prasyarat

1. Python 3.12 atau lebih baru.
2. [`uv`](https://docs.astral.sh/uv/) terpasang.
3. PostgreSQL 16+ berjalan dan dapat dihubungi (default `localhost:5432`).

## 2. Instalasi

```powershell
# 1. Pasang seluruh dependency (termasuk grup dev)
uv sync

# 2. Siapkan konfigurasi lingkungan
Copy-Item .env.example .env
#    lalu edit .env: ganti USER/PASSWORD sesuai PostgreSQL Anda
```

Seluruh kredensial hanya berada di `.env` (tidak pernah di-commit dan tidak
pernah dicetak ke log; URL database selalu dimasking menjadi
`postgresql+psycopg://user:***@host:5432/dbname`).

### Variabel `.env` yang dipakai

| Variabel | Keterangan |
| --- | --- |
| `DATABASE_URL` | Database utama, format `postgresql+psycopg://user:password@host:5432/dbname` |
| `TEST_DATABASE_URL` | Database pengujian terpisah untuk `pytest` |
| `BASE_IMAGE_URL` | Folder/NAS penyimpanan foto Surat Jalan & CCTV |
| `LOG_LEVEL` | Level logging aplikasi (`INFO`, `DEBUG`, ...) |
| `DATABASE_ECHO` | `true` hanya saat debugging query SQLAlchemy |
| `SCALE_COM_PORT` | Port serial indikator timbangan (mis. `COM3`); kosong = mode Simulator |
| `SCALE_BAUDRATE` | Baudrate indikator (default `9600`) |
| `SCALE_DATA_BITS` | Jumlah data bit UART: `5`-`8` (default `8`) |
| `SCALE_PARITY` | Parity UART: `N`/`E`/`O`/`M`/`S` (default `N`) |
| `SCALE_STOP_BITS` | Stop bit: `1`/`1.5`/`2` (default `1`; `1.5` hanya dengan 5 data bit) |
| `SCALE_FLOW_CONTROL` | Handshake serial: `NONE`/`XONXOFF`/`RTSCTS`/`DSRDTR` (default `NONE`) |
| `SCALE_SIMULATOR` | `true` memaksa mode Simulator walau `SCALE_COM_PORT` diisi |
| `BACKUP_DIR` | Folder tujuan **File > Export Backup Data**; kosong = `<proyek>/backups` |

> Indikator timbangan dibaca di latar belakang (`page.run_task` +
> `asyncio.to_thread`) sehingga UI tidak pernah *freezing*; kabel yang terlepas
> hanya membuat status header menjadi `Indikator terputus` dan port dicoba ulang
> otomatis. Tanpa `SCALE_COM_PORT` aplikasi berjalan memakai **mode Simulator**
> (berat tetap `14.520,00 kg`) agar bisa dikembangkan tanpa alat fisik.

> **Konfigurasi Port COM/Baudrate.** Port yang dipakai adalah baris tabel
> `scale_configs` yang disimpan dari menu **Settings > Indikator Timbangan
> (RS232)**; variabel `SCALE_COM_PORT`/`SCALE_BAUDRATE` hanya *fallback* bila
> tabel tersebut belum pernah diisi (mis. instalasi baru). Setelah tombol
> **Simpan Pengaturan** ditekan, pembaca indikator di-*reload* otomatis
> (`AppCoordinator.apply_scale_config`) sehingga Port COM/Baudrate baru langsung
> terpakai **tanpa menutup aplikasi**; `SCALE_SIMULATOR=true` tetap memaksa mode
> Simulator saat pengembangan.
>
> **Format frame UART.** Selain port dan baudrate, menu Settings menyediakan
> pilihan **Data Bits, Parity, Stop Bits,** dan **Flow Control** yang dipetakan
> langsung ke `pyserial` (`bytesize`, `parity`, `stopbits`, `xonxoff`/`rtscts`/
> `dsrdtr`). Nilai default `8-N-1` tanpa handshake cocok untuk mayoritas
> indikator modern; indikator lama yang memakai **7-E-1** cukup memilih
> Data Bits `7` + Parity `Even (E)`. Kombinasi tidak sah (mis. stop bit `1.5`
> dengan 7 data bit, atau flow control tanpa kabel handshake) ditolak di layer
> Logic dengan pesan Bahasa Indonesia, dan nilai `.env` yang tidak dikenal
> diabaikan (aplikasi tetap berjalan dengan default 8-N-1).

## 3. Menyiapkan Database

Buat dua database (utama dan pengujian) dengan `psql`:

```powershell
$env:PGPASSWORD = "password-anda"
psql -U postgres -h localhost -c "CREATE DATABASE jembatan_timbang;"
psql -U postgres -h localhost -c "CREATE DATABASE jembatan_timbang_test;"
```

## 4. Migrasi Database (Alembic)

```powershell
uv run alembic upgrade head      # terapkan seluruh revisi
uv run alembic downgrade base    # kembalikan seluruh revisi (rollback penuh)
uv run alembic current           # revisi yang sedang aktif
uv run alembic revision --autogenerate -m "deskripsi perubahan"
```

URL migrasi dibaca dari `.env`. Untuk menjalankan migrasi ke database lain tanpa
mengubah `.env`:

```powershell
uv run alembic -x database_url=postgresql+psycopg://user:pass@host:5432/dbname upgrade head
```

> Revisi pertama `ac8d5408c828` (Task 0.1.2) membuat tabel `users`,
> `scale_configs`, dan `audit_logs` beserta index dan `CHECK` constraint-nya.
>
> **Guard revisi skema (Task 5.5.2).** Saat start, `main()` memanggil
> `core.database.verify_schema_revision()`. Bila database belum dimigrasikan atau
> masih tertinggal dari head saat ini (`c1a2b3d4e5f6`), aplikasi menampilkan
> dialog **"Skema Database Tidak Sesuai"** dan berhenti sebelum satu pun menu
> dibuka. Jalankan `uv run alembic upgrade head`, lalu buka aplikasi kembali.

### Seeder Akun Administrator Awal

```powershell
uv run python -m core.seeder      # aman dijalankan berulang kali (idempoten)
```

Akun `ADMIN` hanya dibuat bila `username` belum terdaftar, lalu password dan PIN
disimpan sebagai digest **PBKDF2-HMAC-SHA256** (tidak pernah teks polos).
Kredensial awal dibaca dari `.env`:

```text
DEFAULT_ADMIN_USERNAME=admin
DEFAULT_ADMIN_FULL_NAME=Administrator
DEFAULT_ADMIN_PASSWORD=Admin#12345
DEFAULT_ADMIN_PIN=123456
```

> Ganti password/PIN bawaan setelah login pertama (menu **File > Ganti Password**).
> Seeder mencetak peringatan bila masih memakai nilai bawaan tersebut.
>
> Catatan: nilai `.env` yang mengandung `#` **wajib** diapit tanda kutip ganda
> (`DEFAULT_ADMIN_PASSWORD="Admin#12345"`), karena parser `.env` menganggap sisa
> baris setelah `#` sebagai komentar.

## 5. Menjalankan Aplikasi

```powershell
uv run python main.py     # membuka jendela desktop Flet
```

Alur awal aplikasi (Task 0.2.1):

1. **Layar Login** — pilih cepat operator dari daftar akun aktif, masukkan
   password, lalu tekan **Enter** (atau klik **Masuk**).
2. **Shell utama** — header menampilkan mini-indikator berat dan operator aktif,
   diikuti 5 menu: **File**, **Master Data**, **Transaksi**, **Laporan**, dan
   **Settings**. Menu **Settings** hanya dapat dibuka oleh **Admin/Supervisor**;
   operator biasa melihat tombolnya nonaktif.
3. **File** berisi aksi **Ganti Password**, **Export Backup Data**, **Ganti
   Operator (Lock)**, **Keluar Akun (Logout)**, dan **Keluar Aplikasi**. Lock
   Screen mempertahankan sesi perangkat (port serial tidak ditutup) sementara
   operator lain dapat masuk dengan password-nya sendiri.
4. **Settings** (Admin/Supervisor, Task 1.2.1) mengatur **Port COM**, **Baudrate**,
   **Folder Penyimpanan Foto**, serta 4 parameter kalibrasi load cell: **Jumlah
   Load Cell (pcs)**, **Kapasitas per Load Cell (kg)**, **Persentase Error (%)**,
   dan **Minimal Muatan Diterima (kg)**. Kotak **Ambang Batas Valid** bersifat
   *read-only* dan dihitung otomatis dengan `Decimal`:

   ```text
   Margin Error       = Jumlah Load Cell x Kapasitas per Load Cell x %Error / 100
   Ambang Batas Valid = Minimal Muatan Diterima + Margin Error
   ```

   Contoh bawaan: `4 x 50.000 kg x 0,1% = 200,00 kg` sehingga ambang batas valid
   `50,00 + 200,00 = 250,00 kg`. Nilai disimpan ke tabel `scale_configs` beserta
   baris `AuditLog` (`UPDATE_SETTINGS`).

   > Perubahan **Port COM/Baudrate** dipakai pada penjalanan aplikasi berikutnya,
   > karena port dibuka sekali saat *startup*.

### Kamera Berbasis Peran: PLATE, LOAD, DO (Task 5.5.2)

Mulai revisi `c1a2b3d4e5f6`, konfigurasi kamera tidak lagi berupa pasangan kolom
**Sumber Kamera Masuk/Keluar** di `scale_configs`, melainkan daftar baris pada
tabel `cameras`. Menu **Settings** mengelolanya pada kartu **Kamera Per Peran
(PLATE / LOAD / DO)**:

| Peran | Fungsi | Pemicu bawaan |
| --- | --- | --- |
| **PLATE** | Memotret plat nomor kendaraan. | `BOTH` |
| **LOAD** | Memotret bak/muatan untuk bukti visual barang. | `BOTH` |
| **DO** | Memotret Surat Jalan (DO) yang diserahkan pengemudi. | `IN` |

Kolom `trigger_stage` (`IN`/`OUT`/`BOTH`) menentukan tahap penimbangan saat
snapshot diambil otomatis; satu peran hanya boleh punya satu baris (`role`
unik). Snapshot tersimpan di `weighing_ticket_photos` sebagai path relatif
terhadap `BASE_IMAGE_URL`, sehingga laporan tetap bisa menampilkan foto lama
meski URL kamera berubah.

### Sumber Kamera CCTV (HTTP, RTSP/RTMP, Webcam)

Menu **Settings > Hardware Plugins** menerima tiga keluarga sumber kamera pada
kolom **Sumber** setiap kamera peran:

| Bentuk | Contoh |
| --- | --- |
| Snapshot HTTP tanpa login | `http://192.168.1.10/snapshot.jpg` |
| Snapshot HTTP + Basic/Digest | `http://admin:Sandi123@192.168.1.64/ISAPI/Streaming/channels/101/picture` |
| Kanal RTSP/RTMP DVR/NVR | `rtsp://admin:Sandi123@192.168.1.64:554/Streaming/Channels/101` |
| Kamera lokal laptop | `webcam:0` (indeks `0`-`16`, alias `device:0`) |

Contoh path snapshot per merek (ganti `<user>`, `<pass>`, `<ip>`):

| Merek | Contoh |
| --- | --- |
| Hikvision | `http://<user>:<pass>@<ip>/ISAPI/Streaming/channels/101/picture` |
| Dahua | `http://<user>:<pass>@<ip>/cgi-bin/snapshot.cgi?channel=1` |
| Axis | `http://<user>:<pass>@<ip>/axis-cgi/jpg/image.cgi` |
| Uniview (RTSP) | `rtsp://<user>:<pass>@<ip>:554/media/video1` |

> **Paket opsional.** Jalur HTTP memakai `urllib` bawaan Python; jalur
> RTSP/RTMP dan `webcam:<n>` memerlukan OpenCV. Pasang dengan
> `uv sync --extra cameras` (`opencv-python` — Apache 2.0/MIT sehingga bebas
> dipakai komersial maupun internal). Bila paket belum terpasang, hanya sumber
> HTTP yang berfungsi dan sumber lain ditolak dengan pesan
> `uv sync --extra cameras`.
>
> **Catatan operasional.** Kamera mati, URL salah, atau kredensial DVR yang
> ditolak **tidak menggagalkan penimbangan**: plugin hanya mencatat peringatan
> log dan transaksi tetap tersimpan tanpa foto. Kredensial DVR tersimpan sebagai
> teks biasa pada kolom `cameras.source`, jadi batasi akses menu Settings ke
> Admin/Supervisor. `webcam:0` mengunci kamera laptop selama handle terbuka —
> tutup layar penimbangan agar kamera bisa dipakai aplikasi lain. DVR umumnya
> membatasi 2-4 sesi RTSP bersamaan, sehingga kamera PLATE/LOAD/DO sebaiknya
> memakai kanal berbeda pada DVR yang sama.

### Pratinjau Kamera di Layar Penimbangan (Task 5.4.2)

Layar **Transaksi > Penimbangan** menampilkan kartu **Pratinjau Kamera CCTV**
tepat di bawah indikator timbangan, berisi satu frame JPEG untuk setiap kamera
peran (`PLATE`/`LOAD`/`DO`) yang terpicu pada tahap penimbangan aktif — kamera
`IN`/`BOTH` tampil saat Timbang 1, kamera `OUT`/`BOTH` saat Timbang 2:

| Kontrol | Fungsi |
| --- | --- |
| **Ambil Gambar** | Mengambil satu frame dari seluruh kamera tahap aktif saat tombol ditekan. |
| **Auto (1 detik)** | Memperbarui pratinjau otomatis tiap satu detik selama layar terbuka. |
| **Status** | Jam pengambilan terakhir + peran kamera (`Diperbarui 09:15:30 · Kamera PLATE`). |

> **Tanpa video langsung.** Flet 1.x hanya bisa menampilkan gambar, bukan
> RTSP/RTMP/MJPEG, sehingga pratinjau berupa **snapshot JPEG** yang diperbarui
> berkala (realistis 1-3 frame per detik, bergantung kecepatan kamera/DVR).

- Pratinjau **tidak menulis berkas** ke `BASE_IMAGE_URL`; foto tiket tetap hanya
  diambil sekali saat Timbang 1/Timbang 2 disimpan.
- Pratinjau memakai sesi kamera yang **sama** dengan snapshot tiket (handle
  OpenCV di-cache per URL), jadi tidak menambah sesi DVR — tetapi kamera tetap
  "dipegang" selama layar penimbangan terbuka.
- Pratinjau otomatis **berhenti sementara** ketika tiket sedang disimpan atau
  dialog Zero-Net/VOID terbuka, agar tidak berebut frame dengan snapshot tiket.
- Kartu pratinjau hanya tampil bila **Plugin CCTV** aktif dan minimal satu kamera
  peran punya sumber terisi. Kamera mati hanya memunculkan pesan kuning
  *"Pratinjau kamera gagal diambil…"* di bawah gambar; frame terakhir tetap
  terlihat dan **transaksi tidak pernah gagal** karena kamera.
- Interval pratinjau berupa konstanta `CAMERA_PREVIEW_INTERVAL_S` (1,0 detik,
  minimum 0,3 detik) dan belum dapat diubah dari menu Settings.
- Tile pratinjau memakai `ft.Image(gapless_playback=True)`: frame terakhir tetap
  tampil selama data URI berikutnya didekode, sehingga pratinjau **tidak
  berkedip** tiap satu detik. Bila jeda antar-frame terasa berat, kecilkan
  `capture_width`/`capture_height` dan `jpeg_quality` kamera di **Settings >
  Kamera per Peran** agar payload base64 tiap frame lebih ringan.

### Fitur Menu `File` Baru (Task 1.2.1)

- **Ganti Password** — dialog tiga kolom (password lama, baru, konfirmasi).
  Password baru minimal 8 karakter, harus sama dengan konfirmasinya, dan berbeda
  dari yang lama. Password disimpan sebagai digest PBKDF2 dan perubahan dicatat
  pada `AuditLog` (`CHANGE_PASSWORD`). Teks password dihapus dari memori begitu
  dialog ditutup.
- **Export Backup Data** — satu klik, tanpa dialog file. Aplikasi menulis
  snapshot **JSON** seluruh tabel ke `BACKUP_DIR` (default `<proyek>/backups`)
  dengan nama `backup-jembatan-timbang-YYYYMMDD-HHMMSS.json`. Nilai `Decimal`
  disimpan sebagai string dan `datetime` sebagai ISO 8601 sehingga hasilnya
  portabel. Aksi ini dicatat sebagai `EXPORT_BACKUP` pada `AuditLog`.

> Catatan: karena varian database aktif adalah **PostgreSQL** (`05-2`), backup
> tidak berupa salinan berkas `.db` melainkan dump JSON lintas backend.

### Manajemen User (Task 5.6.1)

Menu **Settings > Manajemen User** mengelola akun pada tabel `users`. Hanya
Admin/Supervisor yang dapat membuka menu Settings.

- **Tambah akun.** Isi Username (huruf kecil, angka, titik, garis bawah; 3-50
  karakter), Nama Lengkap, Password minimal 8 karakter beserta konfirmasinya,
  dan PIN otorisasi tepat 6 digit. Peran bawaan akun baru adalah Operator.
- **Ubah akun.** Pilih baris pada daftar lalu ubah nama, peran, atau status.
  Biarkan Password dan PIN kosong untuk mempertahankan digest lama; isi keduanya
  bila ingin mereset kredensial.
- **Nonaktifkan, bukan hapus.** Tiket, `AuditLog`, dan `captured_by_id` foto
  mereferensikan `users`, sehingga akun tidak pernah dihapus permanen. Tombol
  **Nonaktifkan**/**Aktifkan** membalik `is_active`; akun nonaktif hilang dari
  pilihan cepat layar login tetapi seluruh riwayatnya tetap utuh.
- **Pengaman anti-lockout.** Aplikasi menolak menonaktifkan akun yang sedang
  dipakai, menonaktifkan atau menurunkan peran Administrator aktif terakhir, dan
  Supervisor yang mencoba menambah/mengubah akun Administrator.
- **Audit.** Setiap perubahan dicatat sebagai `CREATE_USER`, `UPDATE_USER`,
  `DISABLE_USER`, atau `ENABLE_USER` pada `AuditLog` dengan
  `target_table = users`.
- **PIN** dipakai ulang pada dialog otorisasi koreksi berat dan pembatalan tiket
  (VOID), jadi pastikan setiap operator memiliki PIN 6 digit.

> **Akun Admin terkunci.** Bila seluruh akun Administrator tidak dapat dipakai,
> aktifkan kembali salah satunya langsung di database
> (`UPDATE users SET is_active = TRUE WHERE username = '...';`) lalu login dan
> perbaiki peran akun lain. Seeder `.env` (`DEFAULT_ADMIN_USERNAME` /
> `DEFAULT_ADMIN_PASSWORD`) hanya membuat akun saat tabel `users` masih kosong.

## 6. Menjalankan Pengujian

```powershell
uv run pytest                                   # seluruh test
uv run pytest tests/unit                        # test headless (tanpa database)
uv run pytest -m integration                    # test yang butuh PostgreSQL
uv run pytest --cov=modules --cov=hardware      # laporan cakupan (target >= 80%)
```

Test integrasi memakai database pada `TEST_DATABASE_URL` dan setiap test berjalan
di dalam transaksi yang di-`rollback()` setelah selesai. Bila URL pengujian belum
diisi atau server tidak dapat dihubungi, test integrasi **di-skip** dengan pesan
yang jelas (bukan gagal), sehingga `uv run pytest tests/unit` tetap dapat
dijalankan tanpa PostgreSQL.

## 7. Struktur Proyek

```text
.
├── main.py                  # Entry point (< 20 baris): AppCoordinator + AuthCoordinator
├── alembic/                 # Scaffold migrasi standar (render_as_batch=False)
│   ├── env.py               # Resolusi URL: -x database_url -> alembic.ini -> .env
│   └── versions/            # Berkas revisi migrasi
├── core/                    # Fondasi lintas modul (tanpa import modules/)
│   ├── app_coordinator.py   # Shell: header mini-berat, 5 menu, lifecycle jendela
│   ├── base_logic.py        # BaseLogic: _read() & _mutate() (commit/rollback)
│   ├── config.py            # pydantic-settings + masking kredensial
│   ├── database.py          # Engine & session PostgreSQL (pool 10/20, pre_ping)
│   ├── exceptions.py        # Hierarki WeighbridgeError
│   ├── permissions.py       # Aturan peran 5 menu utama (murni Python)
│   ├── seeder.py            # Seeder idempoten akun ADMIN bawaan
│   ├── security.py          # Hashing password/PIN (PBKDF2-HMAC-SHA256)
│   ├── shell_state.py       # ShellState + format berat (murni dataclass)
│   └── theme.py             # Tema Flet 1.x, palet warna, token layout
├── hardware/
│   └── plugins/             # Plugin CCTV, Barrier Gate, RFID/ANPR (Fase 4)
├── models/                  # Tabel SQLAlchemy 2.0 (Task 0.1.2 dan seterusnya)
│   ├── base.py              # DeclarativeBase + AuditMixin (created_at/updated_at)
│   ├── auth.py              # User + UserRole (ADMIN/SUPERVISOR/OPERATOR)
│   ├── master.py            # ScaleConfig (serial, kalibrasi, plugin, image URL)
│   └── transaction.py       # AuditLog
├── modules/
│   ├── auth/                # Login & Lock Screen (MVVC lengkap sejak Task 0.2.1)
│   │   ├── auth_state.py    # AuthState + OperatorOption (tanpa flet/sqlalchemy)
│   │   ├── auth_logic.py    # AuthLogic(BaseLogic): kredensial + audit trail
│   │   ├── auth_view.py     # Rendering Flet 1.x (tanpa SQLAlchemy)
│   │   └── auth_coordinator.py  # Event -> Logic asinkron -> State -> shell
│   ├── dashboard/           # Welcome dashboard real-time
│   ├── weighing/            # Siklus timbang 2 tahap
│   ├── master_data/         # Kendaraan, armada, relasi, material
│   ├── history/             # Riwayat, cetak PDF, ekspor Excel
│   └── settings/            # Konfigurasi timbangan, plugin, pengguna
└── tests/
    ├── conftest.py          # Fixture DB terisolasi + config Alembic
    ├── fakes.py             # FakePage & StubAuthLogic untuk test headless
    ├── unit/                # Test headless (tanpa GUI & tanpa database)
    ├── integration/         # Test transaksi database & constraint
    └── e2e/                 # Test alur penuh antar modul
```

Setiap modul fitur di `modules/<nama>/` berisi empat lapisan terpisah:
`*_state.py`, `*_logic.py`, `*_view.py`, dan `*_coordinator.py`.

## 8. Konvensi Kode Singkat

- Komentar, docstring, log, dan identifier berbahasa **Inggris**; seluruh teks UI
  dan pesan error pengguna berbahasa **Indonesia**.
- `from __future__ import annotations` + type hints wajib pada setiap fungsi.
- `logging.getLogger(__name__)` di level modul; `print()` dilarang.
- Nilai berat/uang memakai `Decimal` di Python dan `Numeric(12, 2)` di database.
- Tidak boleh ada API Flet 0.x (`ft.app`, `ft.colors`, `ft.icons`,
  `ft.ElevatedButton`, `page.go`, ...); gunakan `ft.run`, `ft.Colors`, `ft.Icons`,
  `ft.Button`, dan `page.push_route`.

