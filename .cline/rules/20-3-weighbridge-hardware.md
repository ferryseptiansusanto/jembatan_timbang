# 20-3 — Weighbridge Hardware & Plugin Architecture Rules

## Pembaca Indikator Timbangan Utama (`hardware/serial_reader.py`)

1. **Multi-Mode Support:** `ScaleReader` wajib mendukung mode koneksi serial RS232 (`pyserial`) maupun mode **Simulator** (untuk pengembangan dan pengujian tanpa alat fisik).
2. **Parser Fleksibel:** Mampu mem-parsing berbagai format output indikator timbangan industri (misal `ST,GS,+0014520kg`, `US,NT,-0000010 kg`) menjadi objek terstruktur `ScaleReading(weight_kg: Decimal, is_stable: bool, is_connected: bool, raw_text: str)`.
3. **Resilience & Non-Blocking:** Pembacaan serial dijalankan secara asinkron di latar belakang (`page.run_task` + `asyncio.to_thread`). Jika kabel terputus (`serial.SerialException`), ubah status menjadi `DISCONNECTED` tanpa membuat aplikasi crash, dan tutup port bersih saat aplikasi ditutup.

## Arsitektur Plugin Perangkat Keras Opsional (`hardware/plugins/`)

Seluruh perangkat tambahan dibangun sebagai *plugin* opsional yang mewarisi kelas abstrak `BaseHardwarePlugin` (`hardware/plugins/base.py`) dan dikelola oleh `HardwarePluginManager`:

1. **Prinsip Isolasi & Non-Blocking (Kritis):**
   - Setiap plugin memiliki properti `is_enabled` yang dikendalikan melalui menu **Settings**. Jika dinonaktifkan, plugin tidak dijalankan.
   - Kegagalan jaringan, timeout HTTP, atau kamera mati pada plugin **tidak boleh menggagalkan** penyimpanan transaksi penimbangan utama; cukup catat peringatan di log dan tampilkan notifikasi ringan.
2. **Plugin 1 — Kamera Multi-Peran (`hardware/plugins/cctv_plugin.py`):**
   - Membaca konfigurasi dari tabel `cameras` (bukan `scale_configs`): tiga peran tetap `PLATE` (plat nomor), `LOAD` (muatan truk), dan `DO` (Surat Jalan).
   - Setiap kamera memiliki `trigger_stage` (`IN` / `OUT` / `BOTH`) yang menentukan kapan snapshot diambil: peran `PLATE` dan `DO` umumnya `IN`, peran `LOAD` memakai `BOTH` (Timbang 1 dan Timbang 2).
   - Sumber gambar: HTTP snapshot, RTSP (melalui OpenCV bila terpasang), atau `webcam:<index>`; hasilnya dinormalisasi memakai `capture_width`/`capture_height`, `rotation_degrees`, `flip_horizontal`/`flip_vertical`, lalu dikompresi dengan `jpeg_quality`.
   - Menyimpan file `.jpg` ke direktori `BASE_IMAGE_URL` dan mengembalikan **path relatif** berpola `<tahun>/<bulan>/<ticket_no>_<role>_<stage>.jpg`, lalu men-*upsert* satu baris `weighing_ticket_photos` per slot.
   - `ScaleConfig.cctv_enabled` tetap menjadi **saklar induk**: bila `False`, tidak ada kamera yang dipanggil sama sekali.
   - Kegagalan satu kamera (HTTP 500, timeout, webcam sibuk) hanya menghasilkan `PluginResult` gagal + notifikasi ringan; foto slot lain dan penyimpanan tiket tetap berjalan.
3. **Plugin 2 — Palang Otomatis / Barrier Gate (`hardware/plugins/gate_plugin.py`):**
   - Mengirimkan sinyal buka palang (via HTTP API / Modbus TCP / Serial Relay ke `gate_endpoint_url`) secara asinkron setelah tiket Timbang 1 (`OPEN`) atau Timbang 2 (`CLOSED`) berhasil tersimpan.
4. **Plugin 3 — RFID / ANPR Reader (`hardware/plugins/rfid_anpr_plugin.py`):**
   - Mendengarkan pembacaan tag RFID atau deteksi plat nomor ANPR secara asinkron untuk mengisi otomatis kolom `plate_number` pada layar penimbangan ketika kendaraan mendekati platform.
