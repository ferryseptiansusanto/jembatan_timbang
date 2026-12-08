"""Unit tests for ``modules.auth.auth_view`` (Task 0.2.1).

Verifies pure rendering: the view reads the state, exposes the Enter submit
handler, and delegates every event to the coordinator. It must never import
SQLAlchemy nor use a removed Flet 0.x API.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import flet as ft

from core import permissions, theme
from modules.auth import auth_view
from modules.auth.auth_state import AuthState, OperatorOption
from modules.auth.auth_view import AuthView

REMOVED_FLET_0X_APIS = (
    "ft.app(",
    "ft.colors.",
    "ft.icons.",
    "ft.ElevatedButton",
    "ft.alignment.",
    "ft.padding.",
    "ft.InputBorder",
    "page.go(",
    "page.show_snack_bar(",
)


class RecordingCoordinator:
    """Records the events delegated by the view."""

    def __init__(self) -> None:
        self.selected: list[int] = []
        self.passwords: list[str | None] = []
        self.submitted: list[str | None] = []

    def select_operator(self, user_id: int) -> None:
        self.selected.append(user_id)

    def update_password(self, value: str | None) -> None:
        self.passwords.append(value)

    def submit_login(self, password: str | None = None) -> None:
        self.submitted.append(password)


def _state() -> AuthState:
    state = AuthState(app_version="0.1.0")
    state.set_operator_options(
        [
            OperatorOption(
                user_id=1,
                username="admin",
                full_name="Ferry",
                role=permissions.ROLE_ADMIN,
            ),
            OperatorOption(
                user_id=2,
                username="operator1",
                full_name="Operator Satu",
            ),
        ]
    )
    return state


def _view(state: AuthState | None = None) -> tuple[AuthView, RecordingCoordinator]:
    coordinator = RecordingCoordinator()
    active_state = state if state is not None else _state()
    view = AuthView(active_state, coordinator)  # type: ignore[arg-type]
    return view, coordinator


def test_login_screen_renders_a_container() -> None:
    view, _ = _view()

    screen = view.build_login_screen()

    assert isinstance(screen, ft.Container)
    assert screen.expand is True
    assert view.root is screen


def test_lock_screen_reuses_the_same_layout() -> None:
    state = _state()
    state.lock()
    view, _ = _view(state)

    screen = view.build_lock_screen()

    assert isinstance(screen, ft.Container)
    assert view.root is screen


def test_password_field_supports_enter_submit_and_reveal() -> None:
    view, _ = _view()
    view.build_login_screen()

    field = view.password_field

    assert field.password is True
    assert field.can_reveal_password is True
    assert field.autofocus is True
    assert field.on_submit is not None
    assert field.on_change is not None
    assert isinstance(field.border, ft.OutlineInputBorder)


def test_operator_tiles_are_rendered_per_option() -> None:
    view, _ = _view()
    view.build_login_screen()

    assert len(view.operator_section.controls) == 2


def test_empty_operator_list_shows_an_indonesian_hint() -> None:
    view, _ = _view(AuthState())

    view.build_login_screen()

    hint = view.operator_section.controls[0]
    assert isinstance(hint, ft.Text)
    assert "Belum ada akun operator aktif" in hint.value


def test_selected_operator_is_highlighted() -> None:
    state = _state()
    state.select_operator(1)
    view, _ = _view(state)

    view.build_login_screen()

    first_tile = view.operator_section.controls[0]
    second_tile = view.operator_section.controls[1]
    assert isinstance(first_tile, ft.Container)
    assert isinstance(second_tile, ft.Container)
    assert first_tile.border.top.width == 2
    assert first_tile.border.top.color == theme.BRAND_SEED_COLOR
    assert second_tile.border.top.width == 1


def test_clicking_a_tile_delegates_to_the_coordinator() -> None:
    view, coordinator = _view()
    view.build_login_screen()

    tile: Any = view.operator_section.controls[1]
    tile.on_click(None)

    assert coordinator.selected == [2]


def test_submit_button_is_disabled_without_a_selection() -> None:
    view, _ = _view()
    view.build_login_screen()

    assert view.submit_button.disabled is True
    assert view.submit_button.content == auth_view.SUBMIT_LABEL


def test_submit_button_is_enabled_once_ready() -> None:
    state = _state()
    state.select_operator(2)
    state.update_password("Rahasia#2026")
    view, _ = _view(state)

    view.build_login_screen()

    assert view.submit_button.disabled is False


def test_enter_key_delegates_the_typed_password() -> None:
    state = _state()
    state.select_operator(2)
    view, coordinator = _view(state)
    view.build_login_screen()
    view.password_field.value = "Rahasia#2026"

    view.password_field.on_submit(None)

    assert coordinator.submitted == ["Rahasia#2026"]


def test_password_change_delegates_the_value() -> None:
    view, coordinator = _view()
    view.build_login_screen()
    view.password_field.value = "abc"

    view.password_field.on_change(None)

    assert coordinator.passwords == ["abc"]


def test_clicking_the_submit_button_delegates() -> None:
    state = _state()
    state.select_operator(1)
    view, coordinator = _view(state)
    view.build_login_screen()
    view.password_field.value = "Rahasia#2026"

    assert view.submit_button.on_click is not None
    view.submit_button.on_click(None)

    assert coordinator.submitted == ["Rahasia#2026"]


def test_refresh_shows_the_error_message() -> None:
    state = _state()
    view, _ = _view(state)
    view.build_login_screen()
    assert view.error_text.visible is False

    state.error_message = "Password salah. Silakan coba lagi."
    view.refresh()

    assert view.error_text.visible is True
    assert view.error_text.value == "Password salah. Silakan coba lagi."


def test_refresh_shows_the_busy_state() -> None:
    state = _state()
    state.select_operator(1)
    state.update_password("Rahasia#2026")
    view, _ = _view(state)
    view.build_login_screen()

    state.is_authenticating = True
    view.refresh()

    assert view.submit_button.disabled is True
    assert view.submit_button.content == auth_view.BUSY_LABEL
    assert view.password_field.disabled is True


def test_refresh_shows_the_previous_operator_on_the_lock_screen() -> None:
    state = _state()
    state.sign_in(
        user_id=2,
        username="operator1",
        full_name="Operator Satu",
        role=permissions.ROLE_OPERATOR,
    )
    state.lock()
    view, _ = _view(state)

    view.build_lock_screen()

    assert state.screen_title == "Ganti Operator"
    assert view._previous_text.visible is True
    assert "Operator Satu" in view._previous_text.value


def test_footer_shows_the_app_version() -> None:
    view, _ = _view()

    view.build_login_screen()

    assert view._footer_text.value == "Versi 0.1.0"


def test_view_module_avoids_removed_flet_0x_apis() -> None:
    source = Path(auth_view.__file__).read_text(encoding="utf-8")

    for removed_api in REMOVED_FLET_0X_APIS:
        assert removed_api not in source, f"API Flet 0.x terdeteksi: {removed_api}"


def test_view_module_never_imports_sqlalchemy() -> None:
    source = Path(auth_view.__file__).read_text(encoding="utf-8")

    assert "import sqlalchemy" not in source
    assert "from sqlalchemy" not in source
    assert "Session" not in source


def test_view_never_calls_update() -> None:
    source = Path(auth_view.__file__).read_text(encoding="utf-8")

    assert ".update()" not in source
    assert "page.update" not in source

