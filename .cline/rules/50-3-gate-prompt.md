---
disabled: true
---
# 50-3 — Gate Prompt Template

## Template Gate Check

```markdown
Epic [Epic X.Y] / Fase [X] selesai. Lakukan GATE CHECK.

### Checklist Gate
- [ ] Semua task pada epic/fase ini berstatus DONE
- [ ] Setiap task pada fase ini sudah memiliki baris `**Status:** ✅ DONE` di `.cline/roadmap.md` (tidak ada task `DONE` yang statusnya kosong)
- [ ] Seluruh test suite (unit, integration, e2e) PASS
- [ ] Coverage minimal 80% terpenuhi (`uv run pytest --cov=modules --cov=hardware`)
- [ ] Kepatuhan MVVC terpenuhi (tidak ada import lintas batas di `*_view.py` maupun `*_state.py`)
- [ ] Tidak ada API Flet 0.x yang tersisa
- [ ] Pembacaan serial & plugin hardware berjalan asinkron tanpa memblokir UI
- [ ] Tidak ada TODO/FIXME kritis yang tertinggal
- [ ] Skrip migrasi Alembic memiliki `upgrade()` dan `downgrade()` yang valid

### Yang Harus Dilaporkan
1. Daftar task yang telah selesai beserta statusnya
2. Hasil eksekusi `pytest` (total pass/fail dan persentase coverage)
3. Bukti pemenuhan DoD masing-masing task
4. Risiko teknis yang tersisa
5. Rekomendasi: LANJUT ke fase berikutnya / FIX DULU / BUTUH KEPUTUSAN

### Aturan
- Jangan lanjut ke fase berikutnya sebelum gate check ini disetujui.
- Jangan menutupi kegagalan test atau warning linter.

MULAI GATE CHECK.
```
