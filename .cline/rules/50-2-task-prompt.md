---
disabled: true
---
# 50-2 — Task Prompt Template

## Template Kosong (Salin Saat Memulai Task)

```markdown
Kerjakan Task [TASK-ID] — [JUDUL TASK].

### Konteks
- Fase: [Fase X]
- Epic: [Epic X.Y]
- Dependency: [task sebelumnya yang sudah DONE]

### Deskripsi
[Deskripsi spesifik fitur/perbaikan yang dikerjakan sesuai pemisahan MVVC: State, Logic, View, Coordinator]

### File yang Relevan
- modules/[nama_modul]/[nama_modul]_state.py
- modules/[nama_modul]/[nama_modul]_logic.py
- modules/[nama_modul]/[nama_modul]_view.py
- modules/[nama_modul]/[nama_modul]_coordinator.py
- tests/...

### DoD (Definition of Done)
- [ ] Pemisahan MVVC terpenuhi (View bebas SQLAlchemy/bisnis logic, State pure dataclass)
- [ ] Kriteria fungsional selesai
- [ ] Test unit/integrasi ditulis dan seluruhnya PASS
- [ ] Tidak ada regresi pada test lama
- [ ] Baris `**Status:** ✅ DONE (tanggal) — …` sudah ditambahkan di `.cline/roadmap.md` (lihat `50-1-cline-execution.md`)

### Aturan
- Ikuti rules aktif (`00`–`06`, `20-*`, dan `50-1-cline-execution.md`).
- Satu task saja. Jangan ubah file di luar scope.
- Jika butuh keputusan desain, BERHENTI dan tanya.

MULAI.
```

## Contoh Pengisian (Modul Jembatan Timbang MVVC)

```markdown
Kerjakan Task T3.2.1 — Implementasi Transaksi Timbang 1 & 2, Surat Jalan (DO), & Foto Dokumen.

### Konteks
- Fase: 3 (Inti Transaksi Penimbangan & Anti-Fraud)
- Epic: 3.2 (Modul Weighing MVVC)
- Dependency: T3.1.1 (Welcome Dashboard MVVC) — DONE

### Deskripsi
Implementasikan modul penimbangan dengan pola MVVC lengkap:
1. `weighing_state.py`: Dataclass state form input (termasuk `do_number`, `supplier_weight`, slot foto `ticket_photos`), live preview Bruto/Tara/Netto/Selisih DO, status stabilitas, dan flag dialog otorisasi.
2. `weighing_logic.py`: Validasi anti double-open ticket, kalkulasi otomatis Gross/Tara/Netto, selisih Surat Jalan (`weight_variance`), arah arus (`IN`/`OUT`), serta penyimpanan foto surat jalan sebagai path URL relatif.
3. `weighing_view.py` & `weighing_coordinator.py`: Antarmuka penimbangan, FilePicker foto surat jalan, serta dialog Zero-Net / Override PIN Supervisor.

### File yang Relevan
- modules/weighing/weighing_state.py
- modules/weighing/weighing_logic.py
- modules/weighing/weighing_view.py
- modules/weighing/weighing_coordinator.py
- tests/unit/test_weighing_logic.py

### DoD (Definition of Done)
- [ ] `weighing_view.py` tidak mengimpor `sqlalchemy` dan `weighing_logic.py` tidak mengimpor `flet`
- [ ] Nomor polisi dengan tiket `OPEN` aktif ditolak dengan `ValueError`
- [ ] Kalkulasi Bruto, Tara, Netto, selisih Surat Jalan, & path foto relatif akurat
- [ ] Seluruh unit test PASS
- [ ] Baris `**Status:** ✅ DONE (tanggal) — …` ditambahkan di `.cline/roadmap.md` pada Task 3.2.1
```
