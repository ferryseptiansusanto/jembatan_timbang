# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec of the Jembatan Timbang desktop client (Task T5.1.1).

Build the one-folder distribution from the project root::

    uv run pyinstaller jembatantimbang.spec --noconfirm

The result is ``dist/JembatanTimbang/JembatanTimbang.exe``. The packaged client
is a thin UI shell: the PostgreSQL database, the shared photo folder
(``BASE_IMAGE_URL``), and the serial scale port stay on the network, so the
following steps are required before shipping the folder to a weighbridge PC:

1. Copy ``.env`` into the ``_internal`` folder of the distribution. The frozen
   ``core.config`` resolves ``PROJECT_ROOT`` from ``sys._MEIPASS``, which is
   ``_internal``, so ``DATABASE_URL``, ``BASE_IMAGE_URL``, and ``SCALE_COM_PORT``
   are read from ``_internal\\.env`` (``_internal\\.env.example`` is bundled).
   Setting the same names as OS environment variables works as well. Secrets are
   never bundled.
2. Run ``alembic upgrade head`` against the PostgreSQL server once.
3. Optional offline start: place the Flet desktop client archive
   (``flet-windows.zip`` of the pinned Flet version) inside
   ``<site-packages>/flet_desktop/app/`` before building. Without it the first
   start downloads the client into ``%USERPROFILE%\\.flet\\client``.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

PROJECT_ROOT = Path(SPECPATH).resolve()
APP_NAME = "JembatanTimbang"

# Flet renders the UI through its Flutter desktop client, which lives outside
# the Python package and therefore is not discovered automatically.
datas = collect_data_files("flet")
binaries: list[tuple[str, str]] = []
flet_hidden: list[str] = []
try:
    flet_datas, flet_binaries, flet_hidden = collect_all("flet_desktop")
except Exception:  # noqa: BLE001 - optional offline client bundle
    flet_datas, flet_binaries, flet_hidden = [], [], []
datas += flet_datas
binaries += flet_binaries

# Bundle the desktop client archive so the weighbridge PCs do not need internet
# access on their first start. The archive is optional: without it the client is
# downloaded once into ``%USERPROFILE%\.flet\client``.
try:
    from flet_desktop import get_artifact_filename, get_package_bin_dir

    flet_client = Path(get_package_bin_dir()) / get_artifact_filename()
    if flet_client.is_file():
        datas.append((str(flet_client), "flet_desktop/app"))
except Exception:  # noqa: BLE001 - optional offline client bundle
    pass

# Templates shipped inside ``_internal`` (never the real ``.env``).
datas.append((str(PROJECT_ROOT / ".env.example"), "."))
datas.append((str(PROJECT_ROOT / "alembic.ini"), "."))
datas.append((str(PROJECT_ROOT / "alembic"), "alembic"))

hiddenimports = sorted(
    set(flet_hidden)
    | {
        "openpyxl.cell._writer",
        "psycopg_binary",
        "reportlab.pdfbase._fontdata",
        "serial.tools.list_ports_windows",
        "sqlalchemy.dialects.postgresql.psycopg",
    }
)

excludes = [
    "PyInstaller",
    "matplotlib",
    "pytest",
    "tests",
    "tkinter",
]

a = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)
