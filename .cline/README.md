# .cline — Standar Arsitektur, Rules, & Skills (COA Structure)

Direktori ini berisi seluruh aturan teknis (`.cline/rules/`) dan alur kerja otomatis (`.cline/skills/`) yang disusun menggunakan sistem penomoran **Chart of Accounts (COA)** agar *reusable* lintas proyek Python + Flet 1.x + SQLAlchemy 2.0, serta terpisah rapi dari aturan domain aplikasi spesifik.

## Struktur Direktori

```text
.cline/
├── rules/
│   ├── 00-stack-uv.md                  # Stack runtime Python >=3.12, package manager uv, & .env
│   ├── 01-python-style.md              # PEP 8, type hints wajib, logging, & error handling
│   ├── 02-architecture-mvvc.md         # Pola MVVC (Model-View-State-Coordinator) & _mutate()
│   ├── 03-flet-ui.md                   # Standar Flet >= 1.1.4 & async UI threading
│   ├── 04-sqlalchemy-core.md           # Standar ORM SQLAlchemy 2.0, Decimal, & Alembic
│   ├── 05-1-db-sqlite.md               # Varian Database: SQLite (WAL mode)
│   ├── 05-2-db-postgresql.md           # Varian Database: PostgreSQL (psycopg v3) [AKTIF]
│   ├── 05-3-db-mysql.md                # Varian Database: MySQL / MariaDB (pymysql)
│   ├── 06-testing-pytest.md            # Standar Pytest & target coverage >= 80%
│   ├── 20-1-app-blueprint.md           # Spesifikasi Menu, 6 Modul MVVC, & Skema Model
│   ├── 20-2-weighbridge-domain.md      # Aturan Bisnis Jembatan Timbang, DO/Foto, & Anti-Fraud
│   ├── 20-3-weighbridge-hardware.md    # RS232 Serial & Plugin Hardware (CCTV, Gate, RFID/ANPR)
│   ├── 50-1-cline-execution.md         # Protokol 1 task per sesi, format laporan, & kewajiban update status roadmap
│   ├── 50-2-task-prompt.md             # Template prompt harian
│   ├── 50-3-gate-prompt.md             # Template Gate Check akhir fase
│   └── 50-4-review-prompt.md           # Template Code Review
│
└── skills/
    ├── buat-migrasi/SKILL.md           # SOP revisi & verifikasi migrasi Alembic
    ├── buat-model/SKILL.md             # SOP pembuatan model SQLAlchemy 2.0 per domain
    ├── buat-modul/SKILL.md             # SOP scaffold 4 file MVVC (_state, _logic, _view, _coordinator)
    ├── buat-seeder/SKILL.md            # SOP pembuatan seeder data idempoten
    ├── buat-service/SKILL.md           # SOP pembuatan cross-module stateless query helper
    └── buat-test/SKILL.md              # SOP pembuatan unit, integration, & E2E test
```

## Cara Mengganti Varian Database (`05-*`)

- Untuk **Client-Server Multi-PC (Proyek Jembatan Timbang ini):** Aktifkan `05-2-db-postgresql.md` (`disabled: false`), dan pastikan `05-1-db-sqlite.md` serta `05-3-db-mysql.md` berstatus `disabled: true`.
- Untuk **Desktop Tunggal Lokal (Proyek lain):** Aktifkan `05-1-db-sqlite.md` (`disabled: false`) dan matikan `05-2` serta `05-3`.

## Cara Memakai Ulang (`Plug-and-Play`) di Proyek Baru

1. Salin seluruh folder `.cline/` ke root proyek baru Anda.
2. Pertahankan kelompok **`00`–`06`** dan **`50-*`** serta seluruh **`skills/`**.
3. Hapus atau ganti kelompok **`20-*`** sesuai domain perangkat lunak baru yang akan dibangun.
