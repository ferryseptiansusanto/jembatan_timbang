---
name: buat-test
description: Buat suite pengujian otomatis (unit, integration, e2e) menggunakan Pytest dengan cakupan minimal 80%. Gunakan setiap kali menulis atau mengubah kode fitur.
---
### Membuat Suite Pengujian Otomatis (`Pytest`)

Gunakan skill ini setiap kali menyelesaikan implementasi fitur atau perbaikan bug. Ikuti `.cline/rules/06-testing-pytest.md` dan `20-2-weighbridge-domain.md`.

#### 1. Tentukan Lokasi & Jenis Pengujian
- **`tests/unit/`:** Pengujian terisolasi pada `*_logic.py`, `*_service.py`, kalkulasi `Decimal`, parser serial indikator, dan mock hardware plugins tanpa GUI.
- **`tests/integration/`:** Pengujian transaksi database, constraint unik (`IntegrityError`), migrasi Alembic, dan pencatatan `AuditLog`.
- **`tests/e2e/`:** Pengujian alur lengkap melalui `*_coordinator.py` (misal siklus Timbang 1 `OPEN` -> validasi toleransi -> Timbang 2 `CLOSED` / `Zero-Net` / `Override` PIN Supervisor).

#### 2. Cakupan Skenario Wajib (Happy, Edge, & Negative Cases)
Setiap fitur wajib menguji ketiga kelompok skenario berikut:
- **Happy Path:** Alur normal berhasil sesuai spesifikasi (termasuk arah `IN` vs `OUT` dan kalkulasi selisih Surat Jalan `weight_variance`).
- **Edge Case:** Nilai tepat pada ambang batas toleransi (`min_net_weight + margin_error`), kolom opsional Surat Jalan/foto bernilai `None`, dan plat nomor dengan spasi/tanda baca beragam (`L 1234 AB` vs `L-1234-AB`).
- **Negative Case:** Penolakan tiket ganda `OPEN`, penolakan selisih di bawah ambang batas tanpa override, PIN Supervisor salah, akses menu `Settings` oleh `OPERATOR`, serta simulasi CCTV/Gate/Serial terputus (`DISCONNECTED`) tanpa menyebabkan crash.

#### 3. Isolasi & Eksekusi
- Gunakan fixture sesi database terisolasi dari `tests/conftest.py` dan `pytest-mock` untuk mensimulasikan perangkat keras serta I/O file foto.
- Jalankan pengujian dan pastikan seluruhnya lulus dengan coverage minimal 80%:
```bash
uv run pytest --cov=modules --cov=hardware
```
