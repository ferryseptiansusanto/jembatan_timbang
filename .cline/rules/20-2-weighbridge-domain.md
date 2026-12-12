---
disabled: true
---
# 20-2 — Weighbridge Domain & Anti-Fraud Rules

## Alur Transaksi Penimbangan (2 Tahap)

1. **Timbang 1 (Masuk / `OPEN`):**
   - Kendaraan naik ke platform. Sistem menangkap berat stabil (`weight_1`), mencatat `time_1`, dan menerbitkan tiket unik (`WB-YYYYMMDD-XXXX`) berstatus `OPEN`.
   - Operator dapat mengisi Nomor Surat Jalan (`do_number`), Berat Surat Jalan (`supplier_weight`), serta melampirkan **Foto Surat Jalan** (`ft.FilePicker`) yang disalin ke direktori gambar terpusat dan dicatat sebagai baris `weighing_ticket_photos` (`role=DO`, `stage=IN`, `source=UPLOAD`).
   - Jika plugin kamera aktif, snapshot dari kamera berperan `PLATE`, `LOAD`, dan `DO` (yang `trigger_stage`-nya mencakup `IN`) disimpan sebagai baris `weighing_ticket_photos` dengan `stage=IN`.
2. **Timbang 2 (Keluar / `CLOSED`):**
   - Operator memilih tiket `OPEN` berdasarkan Nomor Polisi. Sistem menangkap berat kedua (`weight_2`) dan `time_2`.
   - Kalkulasi otomatis (menggunakan `Decimal`):
     - `gross_weight` (Bruto) = `max(weight_1, weight_2)`
     - `tare_weight` (Tara) = `min(weight_1, weight_2)`
     - `net_weight` (Netto) = `gross_weight - tare_weight`
     - `flow_type` = `"IN"` (Penerimaan/Bongkar) jika `weight_1 > weight_2`, atau `"OUT"` (Pengiriman/Muat) jika `weight_2 > weight_1`.
     - Jika `supplier_weight` diisi: `weight_variance = net_weight - supplier_weight` (nilai negatif = susut/kurang timbang, positif = lebih).
   - Jika plugin kamera aktif, snapshot dari kamera yang `trigger_stage`-nya mencakup `OUT` (`PLATE` dan `LOAD`) disimpan sebagai baris `weighing_ticket_photos` dengan `stage=OUT`.

## Validasi Toleransi 2 Lapis & Penanganan Selisih Kecil

1. **Rumus Ambang Batas Dinamis:**
   - `margin_error = loadcell_count * loadcell_capacity_kg * (loadcell_error_percent / Decimal("100"))`
   - `valid_threshold = min_net_weight_kg + margin_error`
2. **Jika `net_weight <= valid_threshold`:**
   - Transaksi normal ditolak dengan pesan informatif yang merinci nilai selisih, minimal muatan, dan margin error *load cell*.
   - Operator diarahkan pada dua pilihan di dialog konfirmasi:
     1. **Tutup sebagai Batal Muat (`Zero-Net`):** `status = "CLOSED"`, `flow_type = "ZERO_NET"`, `is_zero_net = True`, `net_weight = Decimal("0.00")`. Tidak dihitung ke akumulasi tonase barang.
     2. **Otorisasi PIN Supervisor (`Override`):** Memvalidasi PIN akun berstatus `SUPERVISOR` atau `ADMIN` untuk mengizinkan pengiriman/penerimaan sampel bermuatan ringan, menyimpan `override_by`, dan mencatat ke `AuditLog`.

## Aturan Anti-Fraud & Manajemen Kendaraan Hybrid

1. **Normalisasi Plat Nomor & Anti Double-Open:** Plat nomor wajib dinormalisasi (`re.sub(r"[^A-Z0-9]", "", raw_plate.upper())`). Satu plat nomor dilarang memiliki lebih dari satu tiket `OPEN` aktif.
2. **Kendaraan Hybrid:** Input plat nomor bersifat ketik bebas dengan *smart autocomplete* dari `Vehicle` maupun riwayat `WeighingTicket`, disertai opsi centang *Simpan ke Master Data*. Tampilkan peringatan kuning (*soft warning*) jika berat kosong menyimpang jauh dari `standard_tare_kg` historis.
3. **Stability Check & Zero-Return Rule:** Tombol simpan hanya aktif saat indikator mengirim flag stabil (`ST`). Setelah tiket selesai, platform wajib kembali ke rentang `±zero_band_kg` sebelum transaksi baru dapat dimulai.
4. **Immutability Tiket `CLOSED`:** Tiket `CLOSED` tidak dapat diubah beratnya. Pembatalan (`VOID`) wajib mengisi alasan dan verifikasi PIN Supervisor serta dicatat di `AuditLog`.
