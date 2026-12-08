"""Unit tests for the PyInstaller build spec of Task T5.1.1.

The spec is executed by PyInstaller (``uv run pyinstaller jembatantimbang.spec``)
instead of being imported, so the assertions below only validate the static
content: the entry point, the one-folder layout, the hidden imports required by
the report/recap exporters, and the fact that no secret file is bundled.
"""

from __future__ import annotations

import ast
import types
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = PROJECT_ROOT / "jembatantimbang.spec"

REQUIRED_HIDDEN_IMPORTS = (
    "openpyxl.cell._writer",
    "psycopg_binary",
    "reportlab.pdfbase._fontdata",
    "serial.tools.list_ports_windows",
    "sqlalchemy.dialects.postgresql.psycopg",
)
REQUIRED_EXCLUDES = ("pytest", "tests", "tkinter")


def read_spec() -> str:
    return SPEC_PATH.read_text(encoding="utf-8")


def test_spec_file_exists_and_is_valid_python() -> None:
    assert SPEC_PATH.is_file(), "jembatantimbang.spec hilang"
    ast.parse(read_spec())


def test_spec_builds_a_windowed_one_folder_distribution() -> None:
    spec_text = read_spec()

    assert "main.py" in spec_text
    assert "COLLECT(" in spec_text
    assert "console=False" in spec_text
    assert "name=APP_NAME" in spec_text


def test_spec_bundles_flet_desktop_client_and_templates() -> None:
    spec_text = read_spec()

    assert 'collect_all("flet_desktop")' in spec_text
    assert 'collect_data_files("flet")' in spec_text
    assert "flet_desktop/app" in spec_text
    assert '".env.example"' in spec_text
    assert '"alembic.ini"' in spec_text


def test_spec_never_bundles_secrets() -> None:
    spec_text = read_spec()

    assert "/ .env" not in spec_text
    assert '(PROJECT_ROOT / ".env"' not in spec_text
    assert '.env.example' in spec_text


def test_spec_declares_export_and_hardware_hidden_imports() -> None:
    spec_text = read_spec()

    for hidden_import in REQUIRED_HIDDEN_IMPORTS:
        assert f'"{hidden_import}"' in spec_text, hidden_import


def test_spec_excludes_development_packages() -> None:
    spec_text = read_spec()

    for excluded in REQUIRED_EXCLUDES:
        assert f'"{excluded}"' in spec_text, excluded


def test_spec_respects_the_line_length_limit() -> None:
    too_long = [
        (number, len(line))
        for number, line in enumerate(read_spec().splitlines(), start=1)
        if len(line) > 88
    ]

    assert not too_long, f"Baris melebihi 88 kolom: {too_long}"


def test_spec_executes_with_stubbed_pyinstaller_functions() -> None:
    pytest.importorskip("PyInstaller")

    recorded: dict[str, dict[str, object]] = {}

    def analysis(scripts: list[str], **kwargs: object) -> types.SimpleNamespace:
        recorded["analysis"] = {"scripts": scripts, **kwargs}
        return types.SimpleNamespace(
            pure=["main"],
            binaries=list(kwargs["binaries"]),  # type: ignore[arg-type]
            datas=list(kwargs["datas"]),  # type: ignore[arg-type]
            scripts=scripts,
        )

    def pyz(pure: list[str], *args: object, **kwargs: object) -> object:
        recorded["pyz"] = kwargs
        return object()

    def exe(*args: object, **kwargs: object) -> object:
        recorded["exe"] = kwargs
        return object()

    def collect(*args: object, **kwargs: object) -> object:
        recorded["collect"] = kwargs
        return object()

    namespace: dict[str, object] = {
        "__name__": "jembatantimbang_spec",
        "SPECPATH": str(PROJECT_ROOT),
        "Analysis": analysis,
        "PYZ": pyz,
        "EXE": exe,
        "COLLECT": collect,
    }

    exec(compile(read_spec(), str(SPEC_PATH), "exec"), namespace)

    analysis_call = recorded["analysis"]
    assert analysis_call["scripts"] == [str(PROJECT_ROOT / "main.py")]
    assert analysis_call["pathex"] == [str(PROJECT_ROOT)]
    assert recorded["exe"]["console"] is False
    assert recorded["collect"]["name"] == "JembatanTimbang"

    bundled = dict(analysis_call["datas"])  # type: ignore[arg-type]
    assert bundled[str(PROJECT_ROOT / ".env.example")] == "."
    assert "flet_desktop" in " ".join(bundled.values())

