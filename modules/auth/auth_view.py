"""Pure Flet 1.x rendering for the login and lock screens.

The view only reads :class:`modules.auth.auth_state.AuthState` and delegates every
user event to :class:`modules.auth.auth_coordinator.AuthCoordinator`
(``.cline/rules/02-architecture-mvvc.md`` and ``03-flet-ui.md``):

* no ``sqlalchemy`` import, no database session, no business calculation,
* no ``update()`` call inside ``__init__`` (the coordinator repaints),
* only Flet >= 1.1.4 APIs (``ft.Button``, ``ft.Colors``, ``ft.Icons``, ...).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import flet as ft

from core import theme
from modules.auth.auth_state import AuthState, OperatorOption

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import
    from modules.auth.auth_coordinator import AuthCoordinator

__all__ = ["AuthView"]

SCREEN_WIDTH = 720
SUBMIT_LABEL = "Masuk"
BUSY_LABEL = "Memverifikasi..."
BUSY_STATUS = "Memeriksa kredensial operator..."
EMPTY_OPERATOR_TEXT = (
    "Belum ada akun operator aktif. Hubungi Admin atau Supervisor."
)


class AuthView:
    """Builds the login / lock screen from the current state."""

    def __init__(self, state: AuthState, coordinator: AuthCoordinator) -> None:
        self.state = state
        self.coordinator = coordinator

        self._screen_title = ft.Text(
            "",
            size=theme.FONT_SIZE_HEADLINE,
            weight=ft.FontWeight.BOLD,
        )
        self._screen_subtitle = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._operator_section = ft.Column(spacing=theme.SPACING_XS)
        self._password_field = ft.TextField(
            label="Password",
            hint_text="Masukkan password operator",
            password=True,
            can_reveal_password=True,
            autofocus=True,
            border=ft.OutlineInputBorder(),
            on_change=self._handle_password_change,
            on_submit=self._handle_submit,
        )
        self._submit_button = ft.Button(
            content=SUBMIT_LABEL,
            icon=ft.Icons.LOGIN,
            on_click=self._handle_submit,
        )
        self._progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )
        self._status_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._error_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._success_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.SUCCESS_COLOR,
            visible=False,
        )
        self._previous_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )
        self._footer_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._root: ft.Control | None = None

    # ------------------------------------------------------------------
    # Controls exposed for the coordinator and the tests
    # ------------------------------------------------------------------
    @property
    def root(self) -> ft.Control | None:
        """The control returned by the last ``build_*`` call."""
        return self._root

    @property
    def password_field(self) -> ft.TextField:
        """The password input (autofocused, ``on_submit`` wired)."""
        return self._password_field

    @property
    def submit_button(self) -> ft.Button:
        """The submit button reflecting ``state.can_submit``."""
        return self._submit_button

    @property
    def operator_section(self) -> ft.Column:
        """The quick operator selection list."""
        return self._operator_section

    @property
    def error_text(self) -> ft.Text:
        """The red error label below the password field."""
        return self._error_text

    # ------------------------------------------------------------------
    # Screen builders
    # ------------------------------------------------------------------
    def build_login_screen(self) -> ft.Control:
        """Build the initial login screen."""
        return self._build_screen()

    def build_lock_screen(self) -> ft.Control:
        """Build the fast operator switch (lock) screen."""
        return self._build_screen()

    def _build_screen(self) -> ft.Control:
        """Assemble the card shown at the centre of the window."""
        card = ft.Container(
            width=SCREEN_WIDTH,
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.all(theme.SPACING_LG),
            content=ft.Column(
                controls=[
                    self._build_brand(),
                    ft.Divider(height=1, color=theme.BORDER_COLOR),
                    self._screen_title,
                    self._screen_subtitle,
                    self._previous_text,
                    self._operator_section,
                    self._password_field,
                    self._error_text,
                    self._success_text,
                    ft.Row(
                        controls=[
                            self._submit_button,
                            self._progress,
                            self._status_text,
                        ],
                        spacing=theme.SPACING_SM,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self._footer_text,
                ],
                spacing=theme.SPACING_MD,
            ),
        )
        self._root = ft.Container(
            expand=True,
            bgcolor=theme.APP_BACKGROUND_COLOR,
            padding=ft.Padding.all(theme.SPACING_LG),
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                controls=[card],
                scroll=ft.ScrollMode.AUTO,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )
        self.refresh()
        return self._root

    def _build_brand(self) -> ft.Control:
        """Brand row with the application title and subtitle."""
        return ft.Row(
            controls=[
                ft.Icon(
                    ft.Icons.SCALE,
                    size=theme.FONT_SIZE_HEADLINE,
                    color=theme.BRAND_SEED_COLOR,
                ),
                ft.Column(
                    controls=[
                        ft.Text(
                            theme.APP_TITLE,
                            size=theme.FONT_SIZE_TITLE,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.Text(
                            "Sistem penimbangan client-server",
                            size=theme.FONT_SIZE_CAPTION,
                            color=theme.MUTED_TEXT_COLOR,
                        ),
                    ],
                    spacing=0,
                    tight=True,
                ),
            ],
            spacing=theme.SPACING_SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _build_operator_tile(self, option: OperatorOption) -> ft.Control:
        """Render one clickable quick selection tile."""
        selected = option.user_id == self.state.selected_operator_id
        return ft.Container(
            padding=ft.Padding.symmetric(
                horizontal=theme.SPACING_MD,
                vertical=theme.SPACING_SM,
            ),
            bgcolor=(
                theme.HIGHLIGHT_BACKGROUND_COLOR
                if selected
                else theme.SURFACE_BACKGROUND_COLOR
            ),
            border=ft.Border.all(
                2 if selected else 1,
                theme.BRAND_SEED_COLOR if selected else theme.BORDER_COLOR,
            ),
            border_radius=theme.RADIUS_SM,
            on_click=lambda event, user_id=option.user_id: (
                self._handle_operator_click(user_id)
            ),
            content=ft.Row(
                controls=[
                    ft.Container(
                        width=36,
                        height=36,
                        bgcolor=(
                            theme.BRAND_SEED_COLOR
                            if selected
                            else theme.MUTED_BACKGROUND_COLOR
                        ),
                        border_radius=18,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Text(
                            option.initial,
                            weight=ft.FontWeight.BOLD,
                            color=(
                                ft.Colors.WHITE
                                if selected
                                else theme.MUTED_TEXT_COLOR
                            ),
                        ),
                    ),
                    ft.Column(
                        controls=[
                            ft.Text(
                                option.full_name,
                                size=theme.FONT_SIZE_BODY,
                                weight=ft.FontWeight.BOLD,
                            ),
                            ft.Text(
                                option.subtitle,
                                size=theme.FONT_SIZE_CAPTION,
                                color=theme.MUTED_TEXT_COLOR,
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


    # ------------------------------------------------------------------
    # State driven refresh (never calls update() itself)
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        """Repaint every control from the current :class:`AuthState`."""
        state = self.state
        self._screen_title.value = state.screen_title
        self._screen_subtitle.value = state.screen_subtitle
        self._sync_operator_section()
        self._password_field.value = state.password_input
        self._password_field.disabled = state.is_authenticating
        self._submit_button.disabled = not state.can_submit
        self._submit_button.content = (
            BUSY_LABEL if state.is_authenticating else SUBMIT_LABEL
        )
        self._progress.visible = state.is_authenticating
        self._status_text.value = BUSY_STATUS if state.is_authenticating else ""
        self._error_text.value = state.error_message
        self._error_text.visible = bool(state.error_message)
        self._success_text.value = state.success_message
        self._success_text.visible = bool(state.success_message)
        self._previous_text.value = (
            f"Operator sebelumnya: {state.current_full_name}"
            if state.is_locked and state.current_full_name
            else ""
        )
        self._previous_text.visible = bool(self._previous_text.value)
        self._footer_text.value = (
            f"Versi {state.app_version}" if state.app_version else ""
        )

    def _sync_operator_section(self) -> None:
        """Rebuild the quick selection list from the state."""
        if not self.state.operator_options:
            self._operator_section.controls = [
                ft.Text(
                    EMPTY_OPERATOR_TEXT,
                    size=theme.FONT_SIZE_BODY,
                    color=theme.MUTED_TEXT_COLOR,
                )
            ]
            return
        self._operator_section.controls = [
            self._build_operator_tile(option)
            for option in self.state.operator_options
        ]

    # ------------------------------------------------------------------
    # Event delegation to the coordinator
    # ------------------------------------------------------------------
    def _handle_operator_click(self, user_id: int) -> None:
        """Delegate a quick operator selection to the coordinator."""
        self.coordinator.select_operator(user_id)

    def _handle_password_change(self, event: object | None = None) -> None:
        """Delegate a password edit to the coordinator."""
        self.coordinator.update_password(self._password_field.value)

    def _handle_submit(self, event: object | None = None) -> None:
        """Delegate the submit button / Enter key to the coordinator."""
        self.coordinator.submit_login(self._password_field.value)

