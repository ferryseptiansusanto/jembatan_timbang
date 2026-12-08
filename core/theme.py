"""Centralised Flet 1.x theme, colour palette, and layout tokens.

Views import these constants instead of hardcoding colours or spacing so the
whole application keeps one visual identity. Only Flet >= 1.1.4 APIs are used
(UPPERCASE ``ft.Colors`` / ``ft.Icons``, ``ft.Alignment``, ``ft.Padding``), see
``.cline/rules/03-flet-ui.md``.
"""

from __future__ import annotations

import flet as ft

APP_TITLE = "Jembatan Timbang"
FONT_FAMILY = "Segoe UI"

BRAND_SEED_COLOR = ft.Colors.BLUE_800
SUCCESS_COLOR = ft.Colors.GREEN_600
WARNING_COLOR = ft.Colors.ORANGE_700
DANGER_COLOR = ft.Colors.RED_700
INFO_COLOR = ft.Colors.BLUE_600
MUTED_TEXT_COLOR = ft.Colors.GREY_600

APP_BACKGROUND_COLOR = ft.Colors.GREY_100
SURFACE_BACKGROUND_COLOR = ft.Colors.WHITE
BORDER_COLOR = ft.Colors.GREY_300
HIGHLIGHT_BACKGROUND_COLOR = ft.Colors.BLUE_50
MUTED_BACKGROUND_COLOR = ft.Colors.GREY_200

WINDOW_DEFAULT_WIDTH = 1440
WINDOW_DEFAULT_HEIGHT = 900
WINDOW_MIN_WIDTH = 1280
WINDOW_MIN_HEIGHT = 760

SPACING_XS = 4
SPACING_SM = 8
SPACING_MD = 16
SPACING_LG = 24
SPACING_XL = 32

RADIUS_SM = 6
RADIUS_MD = 10

FONT_SIZE_DISPLAY = 48
FONT_SIZE_HEADLINE = 28
FONT_SIZE_TITLE = 20
FONT_SIZE_BODY = 14
FONT_SIZE_CAPTION = 12


def build_theme() -> ft.Theme:
    """Return the light Material 3 theme shared by every screen."""
    return ft.Theme(
        color_scheme_seed=BRAND_SEED_COLOR,
        font_family=FONT_FAMILY,
        visual_density=ft.VisualDensity.COMFORTABLE,
        card_bgcolor=ft.Colors.WHITE,
        divider_color=ft.Colors.GREY_300,
    )


def configure_page(page: ft.Page) -> None:
    """Apply the application title, theme, and desktop window defaults.

    Called once by the root coordinator after the page is attached; it never
    calls ``page.update()`` to avoid the Flet lifecycle trap described in
    ``.cline/rules/03-flet-ui.md``.
    """
    page.title = APP_TITLE
    page.theme = build_theme()
    page.theme_mode = ft.ThemeMode.LIGHT
    page.window.width = WINDOW_DEFAULT_WIDTH
    page.window.height = WINDOW_DEFAULT_HEIGHT
    page.window.min_width = WINDOW_MIN_WIDTH
    page.window.min_height = WINDOW_MIN_HEIGHT
