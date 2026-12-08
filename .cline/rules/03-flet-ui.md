# 03 — Flet 1.x UI & MVVC Binding Rules (Reusable)

Target adalah Flet `>= 1.1.4`. Seluruh API Flet 0.x telah dihapus dan akan menyebabkan crash saat runtime.

## API Flet 0.x yang Dihapus & Penggantinya di Flet 1.x

| Jangan Gunakan (Flet 0.x) | Gunakan (Flet >= 1.1.4) |
| --- | --- |
| `ft.app(target=main)` | `ft.run(main)` / `ft.run_async(main)` |
| `page.go("/path")` | `page.push_route("/path")` |
| `ft.ElevatedButton` | `ft.Button(content=...)` |
| `ft.InputBorder.OUTLINE` | `ft.OutlineInputBorder()` |
| `ft.colors.black12` / `ft.icons.SAVE` | `ft.Colors.BLACK_12` / `ft.Icons.SAVE` (UPPERCASE) |
| `ft.alignment.center` / `ft.padding.all(10)` | `ft.Alignment.CENTER` / `ft.Padding.all(10)` |
| `ft.Tab(text="...")` | `ft.Tab(label="...")` di dalam `ft.TabBar` |
| `page.show_snack_bar(...)` | `page.show_dialog(ft.SnackBar(...))` |

## Aturan MVVC pada Lapisan View & Coordinator

1. **Pure Rendering di `*_view.py`:** File `*_view.py` hanya boleh membaca atribut dari `*_state.py` untuk menyusun widget Flet. Seluruh event `on_click`, `on_change`, atau `on_submit` wajib didelegasikan ke metode pada `*_coordinator.py`.
2. **Larangan Import:** `*_view.py` dilarang mengimpor `sqlalchemy`, mengakses sesi database, atau menghitung rumus bisnis secara langsung.
3. **State-Driven UI:** Perubahan tampilan (status tombol, dialog konfirmasi, peringatan, atau pratinjau gambar dari path URL) wajib dikendalikan melalui perubahan properti pada `*_state.py` oleh `*_coordinator.py`.
4. **Lifecycle Aman:** Jangan pernah memanggil `self.update()` atau `control.update()` di dalam `__init__` sebelum kontrol terpasang ke `page`.

## Aturan Threading & Tugas Latar Belakang

1. **Single-Thread UI:** Flet 1.x berjalan pada single thread. Dilarang memanggil `time.sleep()`, I/O jaringan/file berat, atau pembacaan perangkat keras sinkron di dalam event handler tombol.
2. **Async Background Tasks:** Jalankan proses I/O atau polling latar belakang menggunakan `page.run_task(...)` dan bungkus operasi sinkron dengan `await asyncio.to_thread(...)`.
3. **Graceful Shutdown:** Saat `page.window.on_event` menerima `"close"`, hentikan seluruh background task dan tutup resource eksternal dengan bersih.
