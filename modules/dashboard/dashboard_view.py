"""Pure Flet 1.x rendering of the Welcome Dashboard (Task T3.1.1).

The view only reads :class:`modules.dashboard.dashboard_state.DashboardState` and
delegates every user event to
:class:`modules.dashboard.dashboard_coordinator.DashboardCoordinator`
(``.cline/rules/02-architecture-mvvc.md``, ``03-flet-ui.md``):

* no ``sqlalchemy`` import, no database session, no business calculation - the
  tonnage card only shows ``state.summary.net_tonnage_display``,
* no ``update()`` call inside ``__init__`` (the coordinator repaints),
* only Flet >= 1.1.4 APIs (``ft.Button``, ``ft.Colors``, ``ft.Icons``, ...).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import flet as ft

from core import theme
from modules.dashboard.dashboard_state import (
    SCALE_STATUS_CONNECTED,
    SCALE_STATUS_SIMULATOR,
    SHORTCUT_OPEN_WEIGHING,
    STABILITY_STABLE_TEXT,
    DashboardState,
    PluginStatus,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import
    from modules.dashboard.dashboard_coordinator import DashboardCoordinator

__all__ = ["DashboardView"]

SCREEN_SUBTITLE: Final = (
    "Pantau status indikator timbangan, plugin perangkat keras, dan aktivitas "
    "penimbangan hari ini."
)
NO_SESSION_TEXT: Final = "Sesi operator belum aktif"
SESSION_TEXT: Final = "Masuk sebagai {role}"
WEIGHT_CARD_TITLE: Final = "Berat Timbangan Saat Ini"
WEIGHT_UNIT: Final = "kg"
SCALE_STATUS_LABEL: Final = "Status Indikator"
STABILITY_LABEL: Final = "Stabilitas"
PLUGIN_SECTION_TITLE: Final = "Status Plugin Perangkat Keras"
PLUGIN_SECTION_SUBTITLE: Final = (
    "Plugin aktif mengikuti konfigurasi pada menu Settings."
)
NO_PLUGIN_TEXT: Final = "Belum ada konfigurasi plugin perangkat keras."
OPEN_CARD_TITLE: Final = "Tiket OPEN"
OPEN_CARD_CAPTION: Final = "Kendaraan di dalam area timbang"
CLOSED_CARD_TITLE: Final = "Tiket CLOSED"
CLOSED_CARD_CAPTION: Final = "Selesai timbang hari ini"
TONNAGE_CARD_TITLE: Final = "Tonase Bersih"
TONNAGE_CARD_CAPTION: Final = "Netto hari ini tanpa VOID dan Zero-Net"
SHORTCUT_BUTTON_LABEL: Final = f"Buka Layar Transaksi ({SHORTCUT_OPEN_WEIGHING})"
SHORTCUT_HINT: Final = (
    f"Tekan {SHORTCUT_OPEN_WEIGHING} kapan saja untuk membuka layar transaksi "
    "penimbangan."
)
RELOAD_TOOLTIP: Final = "Muat ulang ringkasan hari ini"


class DashboardView:
    """Builds the Welcome Dashboard from the state."""

    def __init__(
        self,
        state: DashboardState,
        coordinator: DashboardCoordinator,
    ) -> None:
        self.state = state
        self.coordinator = coordinator

        self._welcome_text = ft.Text(
            "",
            size=theme.FONT_SIZE_HEADLINE,
            weight=ft.FontWeight.BOLD,
        )
        self._role_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._weight_text = ft.Text(
            "",
            size=theme.FONT_SIZE_DISPLAY,
            weight=ft.FontWeight.BOLD,
            color=theme.BRAND_SEED_COLOR,
        )
        self._weight_unit_text = ft.Text(
            WEIGHT_UNIT,
            size=theme.FONT_SIZE_TITLE,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._status_text = ft.Text(
            "",
            size=theme.FONT_SIZE_TITLE,
            weight=ft.FontWeight.BOLD,
        )
        self._stability_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._plugin_row = ft.Row(controls=[], spacing=theme.SPACING_SM, wrap=True)
        self._open_value = ft.Text(
            "0",
            size=theme.FONT_SIZE_HEADLINE,
            weight=ft.FontWeight.BOLD,
            color=theme.INFO_COLOR,
        )
        self._closed_value = ft.Text(
            "0",
            size=theme.FONT_SIZE_HEADLINE,
            weight=ft.FontWeight.BOLD,
            color=theme.SUCCESS_COLOR,
        )
        self._tonnage_value = ft.Text(
            "0,00 ton",
            size=theme.FONT_SIZE_HEADLINE,
            weight=ft.FontWeight.BOLD,
            color=theme.BRAND_SEED_COLOR,
        )
        self._progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )
        self._error_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._shortcut_button = ft.Button(
            content=SHORTCUT_BUTTON_LABEL,
            icon=ft.Icons.SCALE,
            height=52,
            on_click=self._handle_shortcut_click,
        )
        self._reload_button = ft.IconButton(
            icon=ft.Icons.REFRESH,
            tooltip=RELOAD_TOOLTIP,
            on_click=self._handle_reload_click,
        )
        self._root: ft.Control | None = None

    # ------------------------------------------------------------------
    # Controls exposed for the coordinator and the tests
    # ------------------------------------------------------------------
    @property
    def root(self) -> ft.Control | None:
        """The control returned by the last :meth:`build_panel` call."""
        return self._root

    @property
    def welcome_text(self) -> ft.Text:
        """The ``Selamat datang`` headline."""
        return self._welcome_text

    @property
    def role_text(self) -> ft.Text:
        """The signed in role caption."""
        return self._role_text

    @property
    def weight_text(self) -> ft.Text:
        """The large live weight value."""
        return self._weight_text

    @property
    def status_text(self) -> ft.Text:
        """The scale connection status label."""
        return self._status_text

    @property
    def stability_text(self) -> ft.Text:
        """The stability caption of the last reading."""
        return self._stability_text

    @property
    def plugin_row(self) -> ft.Row:
        """The container holding one chip per hardware plugin."""
        return self._plugin_row

    @property
    def open_value(self) -> ft.Text:
        """The ``Tiket OPEN`` card value."""
        return self._open_value

    @property
    def closed_value(self) -> ft.Text:
        """The ``Tiket CLOSED`` card value."""
        return self._closed_value

    @property
    def tonnage_value(self) -> ft.Text:
        """The ``Tonase Bersih`` card value."""
        return self._tonnage_value

    @property
    def shortcut_button(self) -> ft.Button:
        """The ``F2`` quick action button."""
        return self._shortcut_button

    @property
    def error_text(self) -> ft.Text:
        """The red error message below the header."""
        return self._error_text

    @property
    def reload_button(self) -> ft.IconButton:
        """The ``Muat ulang`` icon button."""
        return self._reload_button

    # ------------------------------------------------------------------
    # Panel builder
    # ------------------------------------------------------------------
    def build_panel(self) -> ft.Control:
        """Build the whole welcome screen from the current state."""
        self._root = ft.Container(
            expand=True,
            bgcolor=theme.APP_BACKGROUND_COLOR,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    self._build_header(),
                    self._error_text,
                    self._build_weight_card(),
                    ft.Row(
                        controls=[
                            self._build_stat_card(
                                OPEN_CARD_TITLE,
                                OPEN_CARD_CAPTION,
                                self._open_value,
                                ft.Icons.LOCAL_SHIPPING,
                                theme.INFO_COLOR,
                            ),
                            self._build_stat_card(
                                CLOSED_CARD_TITLE,
                                CLOSED_CARD_CAPTION,
                                self._closed_value,
                                ft.Icons.DONE_ALL,
                                theme.SUCCESS_COLOR,
                            ),
                            self._build_stat_card(
                                TONNAGE_CARD_TITLE,
                                TONNAGE_CARD_CAPTION,
                                self._tonnage_value,
                                ft.Icons.INVENTORY_2,
                                theme.BRAND_SEED_COLOR,
                            ),
                        ],
                        spacing=theme.SPACING_MD,
                    ),
                    self._build_plugin_card(),
                    self._build_shortcut_card(),
                ],
                spacing=theme.SPACING_MD,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
        )
        self.refresh()
        return self._root

    def refresh(self) -> None:
        """Copy every state value into the already built controls.

        Never calls ``update()``: the coordinator owns the repaint so the view
        stays a pure renderer (``.cline/rules/03-flet-ui.md``).
        """
        state = self.state
        self._welcome_text.value = state.greeting
        self._role_text.value = (
            SESSION_TEXT.format(role=state.role_label)
            if state.role_label
            else NO_SESSION_TEXT
        )

        self._weight_text.value = state.weight_display
        self._weight_text.color = (
            theme.BRAND_SEED_COLOR if state.is_connected else theme.MUTED_TEXT_COLOR
        )
        self._status_text.value = state.scale_status_display
        self._status_text.color = self._scale_status_color(state.scale_status)
        self._stability_text.value = f"{STABILITY_LABEL}: {state.stability_display}"
        self._stability_text.color = (
            theme.SUCCESS_COLOR
            if state.stability_display == STABILITY_STABLE_TEXT
            else theme.MUTED_TEXT_COLOR
        )

        self._open_value.value = state.summary.open_display
        self._closed_value.value = state.summary.closed_display
        self._tonnage_value.value = state.summary.net_tonnage_display

        self._plugin_row.controls = [
            self._build_plugin_chip(plugin) for plugin in state.plugins
        ] or [
            ft.Text(
                NO_PLUGIN_TEXT,
                size=theme.FONT_SIZE_CAPTION,
                color=theme.MUTED_TEXT_COLOR,
            )
        ]

        self._progress.visible = state.is_loading
        self._error_text.value = state.error_message
        self._error_text.visible = bool(state.error_message)

    # ------------------------------------------------------------------
    # Section builders
    # ------------------------------------------------------------------
    def _build_header(self) -> ft.Control:
        return ft.Row(
            controls=[
                ft.Column(
                    controls=[
                        self._welcome_text,
                        self._role_text,
                        ft.Text(
                            SCREEN_SUBTITLE,
                            size=theme.FONT_SIZE_BODY,
                            color=theme.MUTED_TEXT_COLOR,
                        ),
                    ],
                    spacing=theme.SPACING_XS,
                    expand=True,
                ),
                ft.Row(
                    controls=[self._progress, self._reload_button],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _build_weight_card(self) -> ft.Control:
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.all(theme.SPACING_LG),
            content=ft.Column(
                controls=[
                    ft.Text(
                        WEIGHT_CARD_TITLE,
                        size=theme.FONT_SIZE_BODY,
                        weight=ft.FontWeight.W_600,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    ft.Row(
                        controls=[self._weight_text, self._weight_unit_text],
                        spacing=theme.SPACING_SM,
                        vertical_alignment=ft.CrossAxisAlignment.END,
                    ),
                    ft.Row(
                        controls=[
                            ft.Icon(
                                ft.Icons.SENSORS,
                                size=18,
                                color=theme.MUTED_TEXT_COLOR,
                            ),
                            self._status_text,
                            self._stability_text,
                        ],
                        spacing=theme.SPACING_MD,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=theme.SPACING_SM,
            ),
        )

    def _build_stat_card(
        self,
        title: str,
        caption: str,
        value_control: ft.Text,
        icon: ft.Icons,
        accent_color: ft.Colors,
    ) -> ft.Control:
        return ft.Container(
            expand=True,
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Icon(icon, size=20, color=accent_color),
                            ft.Text(
                                title,
                                size=theme.FONT_SIZE_BODY,
                                weight=ft.FontWeight.W_600,
                            ),
                        ],
                        spacing=theme.SPACING_SM,
                    ),
                    value_control,
                    ft.Text(
                        caption,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                ],
                spacing=theme.SPACING_SM,
            ),
        )

    def _build_plugin_card(self) -> ft.Control:
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    ft.Text(
                        PLUGIN_SECTION_TITLE,
                        size=theme.FONT_SIZE_TITLE,
                        weight=ft.FontWeight.W_600,
                    ),
                    ft.Text(
                        PLUGIN_SECTION_SUBTITLE,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    self._plugin_row,
                ],
                spacing=theme.SPACING_SM,
            ),
        )

    def _build_plugin_chip(self, plugin: PluginStatus) -> ft.Control:
        accent_color = (
            theme.SUCCESS_COLOR if plugin.enabled else theme.MUTED_TEXT_COLOR
        )
        icon = ft.Icons.CHECK_CIRCLE if plugin.enabled else ft.Icons.CANCEL
        return ft.Container(
            bgcolor=(
                theme.HIGHLIGHT_BACKGROUND_COLOR
                if plugin.enabled
                else theme.MUTED_BACKGROUND_COLOR
            ),
            border_radius=theme.RADIUS_SM,
            padding=ft.Padding.symmetric(
                horizontal=theme.SPACING_MD,
                vertical=theme.SPACING_SM,
            ),
            content=ft.Row(
                controls=[
                    ft.Icon(icon, size=18, color=accent_color),
                    ft.Column(
                        controls=[
                            ft.Text(
                                plugin.label,
                                size=theme.FONT_SIZE_BODY,
                                weight=ft.FontWeight.W_600,
                            ),
                            ft.Text(
                                plugin.status_text,
                                size=theme.FONT_SIZE_CAPTION,
                                color=accent_color,
                            ),
                        ],
                        spacing=0,
                        tight=True,
                    ),
                ],
                spacing=theme.SPACING_SM,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _build_shortcut_card(self) -> ft.Control:
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Row(
                controls=[
                    ft.Column(
                        controls=[
                            ft.Text(
                                SHORTCUT_HINT,
                                size=theme.FONT_SIZE_BODY,
                                color=theme.MUTED_TEXT_COLOR,
                            ),
                        ],
                        spacing=theme.SPACING_XS,
                        expand=True,
                    ),
                    self._shortcut_button,
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    # ------------------------------------------------------------------
    # Helpers & event handlers
    # ------------------------------------------------------------------
    def _scale_status_color(self, status: str) -> ft.Colors:
        """Colour the connection label: green / orange / red."""
        if status == SCALE_STATUS_CONNECTED:
            return theme.SUCCESS_COLOR
        if status == SCALE_STATUS_SIMULATOR:
            return theme.WARNING_COLOR
        return theme.DANGER_COLOR

    def _handle_shortcut_click(self, event: object | None = None) -> None:
        """Delegate the ``F2`` quick action to the coordinator."""
        self.coordinator.open_weighing()

    def _handle_reload_click(self, event: object | None = None) -> None:
        """Delegate the ``Muat ulang`` action to the coordinator."""
        self.coordinator.reload_summary()
