# 50-1 — Cline Execution Rules

## Aturan Eksekusi (Non-Negotiable)

1. **Satu Task per Prompt:** Kerjakan tepat satu task per sesi perintah. Dilarang melompat ke task berikutnya sebelum task sekarang `DONE` dan disetujui.
2. **Kelengkapan Wajib per Task:** Setiap task wajib menyertakan:
   - (a) Daftar lengkap file yang diubah
   - (b) Pengujian otomatis yang ditulis bersamaan
   - (c) Bukti Definition of Done (hasil test pass)
   - (d) Catatan risiko
3. **Batasan Ruang Lingkup:** Dilarang mengubah atau me-refactor file di luar scope task. Simpan perbaikan terpisah untuk task berikutnya.
4. **Berhenti Jika Ragu:** Jika membutuhkan keputusan desain atau menemui aturan yang ambigu, **BERHENTI** dan ajukan pertanyaan spesifik kepada pengguna.
5. **Migrasi Database:** Semua perubahan skema database wajib melalui skrip migrasi Alembic (mengikuti varian database aktif pada `05-*`) yang memiliki fungsi `upgrade()` dan `downgrade()` yang valid.
6. **Pembaruan Roadmap (Wajib):** Setelah task dinyatakan `DONE`, **wajib** menambahkan baris `**Status:**` pada task terkait di `.cline/roadmap.md` sebelum melapor ke pengguna. Status di chat **tidak menggantikan** catatan roadmap. Ini satu-satunya pengecualian sah terhadap aturan *Batasan Ruang Lingkup* (poin 3) — file roadmap bukan bagian dari scope kode, sehingga boleh dan harus diperbarui setiap task.

## Urutan Kerja & Format Laporan

Urutan wajib:
1. Baca rules relevan (`00`–`06` dan `20-*`)
2. Konfirmasi task
3. Tulis test & kode
4. Jalankan `uv run pytest` hingga seluruhnya `PASS`
5. Verifikasi UI tidak *blocking* dan kepatuhan layer MVVC terjaga
6. Perbarui baris `**Status:**` task terkait di `.cline/roadmap.md` (format pada bagian di bawah)
7. Laporkan dengan format standar di bawah:

```markdown
## TASK [ID] — [JUDUL]

### File Diubah
- path/file1 (baris X-Y)
- .cline/roadmap.md (baris X — menambahkan baris `**Status:**` task [ID])

### Test Ditulis
- tests/file1_test.py (test case A, B, C) -> Hasil: PASS

### Bukti DoD
- [x] DoD 1: [bukti]
- [x] DoD 2: [bukti]

### Risiko & Catatan
- [catatan risiko atau dependensi]

### Status: DONE / BLOCKED / NEED CLARIFICATION
```

## Format Baris `**Status:**` di `.cline/roadmap.md`

- Posisi: tepat **setelah blok `* **Validation:**`** milik task tersebut (satu baris kosong sebelum dan sesudahnya), sebelum heading `### Fase ...` berikutnya.
- Wajib satu baris `*` (bullet) agar sejajar dengan `* **Rules Aktif:**`, `* **Prompt:**`, dan `* **Validation:**`.
- Template:

```markdown
* **Status:** ✅ DONE (YYYY-MM-DD) — [ringkasan artefak: file model + nama file migrasi Alembic,
  state/logic/view/coordinator + fungsi kunci, registrasi di `main.py`]. **[N] test PASS**;
  coverage `[modul]` **[X]%**; seluruh baris ≤ 88 kolom. *Catatan:* [deviasi/dependensi task berikutnya].
```

- Gunakan status berikut secara konsisten: `✅ DONE (YYYY-MM-DD)`, `⛔ BLOCKED (YYYY-MM-DD) — [alasan]`, atau `🟡 NEED CLARIFICATION (YYYY-MM-DD) — [pertanyaan]`.
- Sertakan angka test & coverage **aktual** dari hasil `pytest` terakhir, dan catat setiap deviasi dari spesifikasi prompt (misalnya nama file test berbeda atau backend berbeda).
- Dilarang mengubah/menghapus baris `**Status:**` milik task lain, dan dilarang menandai `DONE` sebelum seluruh test `PASS`.
