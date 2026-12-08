"""Unit tests for ``core.theme`` (Flet 1.x theme and layout tokens).

Guards the Flet 1.x migration: the module must only use the UPPERCASE
``ft.Colors`` / ``ft.VisualDensity`` APIs, never the removed Flet 0.x names.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft

from core import theme

REMOVED_FLET_0X_APIS = (
    "ft.app(",
    "ft.colors.",
    "ft.icons.",
    "ft.ElevatedButton",
    "ft.alignment.",
    "ft.padding.",
    "page.go(",
    "page.show_snack_bar(",
)


def test_build_theme_returns_material_theme() -> None:
    built = theme.build_theme()

    assert isinstance(built, ft.Theme)
    assert built.color_scheme_seed == theme.BRAND_SEED_COLOR
    assert built.font_family == theme.FONT_FAMILY
    assert built.visual_density == ft.VisualDensity.COMFORTABLE


def test_layout_tokens_are_consistent() -> None:
    assert theme.SPACING_XS < theme.SPACING_SM < theme.SPACING_MD < theme.SPACING_LG
    assert theme.WINDOW_MIN_WIDTH <= theme.WINDOW_DEFAULT_WIDTH
    assert theme.WINDOW_MIN_HEIGHT <= theme.WINDOW_DEFAULT_HEIGHT


def test_configure_page_sets_title_theme_and_window_defaults() -> None:
    page = SimpleNamespace(
        title=None,
        theme=None,
        theme_mode=None,
        window=SimpleNamespace(
            width=None,
            height=None,
            min_width=None,
            min_height=None,
        ),
    )

    theme.configure_page(page)

    assert page.title == theme.APP_TITLE
    assert isinstance(page.theme, ft.Theme)
    assert page.theme_mode == ft.ThemeMode.LIGHT
    assert page.window.width == theme.WINDOW_DEFAULT_WIDTH
    assert page.window.height == theme.WINDOW_DEFAULT_HEIGHT
    assert page.window.min_width == theme.WINDOW_MIN_WIDTH
    assert page.window.min_height == theme.WINDOW_MIN_HEIGHT


def test_theme_module_avoids_removed_flet_0x_apis() -> None:
    source = Path(theme.__file__).read_text(encoding="utf-8")

    for removed_api in REMOVED_FLET_0X_APIS:
        assert removed_api not in source, f"API Flet 0.x terdeteksi: {removed_api}"
