---
disabled: true
---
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
2. **Plugin 1 — IP Camera / CCTV Snapshot (`hardware/plugins/cctv_plugin.py`):**
   - Mengambil gambar dari endpoint HTTP Snapshot / RTSP kamera masuk (`cctv_in_url`) saat Timbang 1 dan kamera keluar (`cctv_out_url`) saat Timbang 2.
   - Menyimpan file gambar `.jpg` ke direktori `BASE_IMAGE_URL` dan mengembalikan **path relatif** (contoh: `2026/12/WB-20261207-0001_in.jpg`) untuk disimpan di database.
3. **Plugin 2 — Palang Otomatis / Barrier Gate (`hardware/plugins/gate_plugin.py`):**
   - Mengirimkan sinyal buka palang (via HTTP API / Modbus TCP / Serial Relay ke `gate_endpoint_url`) secara asinkron setelah tiket Timbang 1 (`OPEN`) atau Timbang 2 (`CLOSED`) berhasil tersimpan.
4. **Plugin 3 — RFID / ANPR Reader (`hardware/plugins/rfid_anpr_plugin.py`):**
   - Mendengarkan pembacaan tag RFID atau deteksi plat nomor ANPR secara asinkron untuk mengisi otomatis kolom `plate_number` pada layar penimbangan ketika kendaraan mendekati platform.
