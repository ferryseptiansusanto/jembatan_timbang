---
disabled: true
---
# 50-4 — Code Review Prompt Template

## Template Self-Review Sebelum Selesai Task

```markdown
Lakukan CODE REVIEW mandiri terhadap seluruh perubahan pada Task [TASK-ID] sebelum menyatakan DONE.

### Fokus Audit
1. **Kepatuhan Arsitektur MVVC:**
   - Pastikan `*_state.py` adalah `@dataclass` murni tanpa import `flet` atau `sqlalchemy`.
   - Pastikan `*_logic.py` tidak mengimpor `flet`.
   - Pastikan `*_view.py` tidak mengimpor `sqlalchemy` dan tidak berisi rumus bisnis.
2. **Keamanan & Integritas Data:**
   - Pastikan seluruh input user divalidasi di `Logic` (`ValueError`), `IntegrityError` tertangani di `_mutate()`, dan kredensial `.env` tidak tercetak di log.
   - Pastikan tiket `CLOSED` bersifat *immutable* dan setiap pengecualian (`Override`/`VOID`) tercatat di `AuditLog`.
3. **Responsivitas & Hardware Resilience:**
   - Pastikan tidak ada operasi I/O jaringan (CCTV/Gate/Database) atau `serial.readline()` sinkron yang memblokir thread UI Flet.
4. **Kualitas Pengujian:**
   - Pastikan tersedia test untuk *happy path*, *edge case*, dan *negative case*.
5. **Kelengkapan Dokumentasi Task:**
   - Pastikan baris `**Status:** ✅ DONE (tanggal) — …` sudah ditambahkan di `.cline/roadmap.md` pada task ini, dengan angka test & coverage aktual (aturan `50-1-cline-execution.md` poin 6).
   - Pastikan deviasi dari prompt (nama file test, backend, dsb.) tercatat di baris status tersebut, bukan hanya di laporan chat.

### Output Review
Laporkan temuan kritis (jika ada) beserta perbaikannya, lalu konfirmasi kesiapan status DONE.
```
