"""Unit tests for ``modules.auth.auth_state`` (Task 0.2.1).

Covers the happy path (sign in / sign out), the edge cases (stale selection after
reload, unknown operator id) and the negative case (a locked screen keeps no
password in memory).
"""

from __future__ import annotations

from pathlib import Path

from core import permissions
from modules.auth import auth_state
from modules.auth.auth_state import AuthState, OperatorOption


def _options() -> list[OperatorOption]:
    return [
        OperatorOption(
            user_id=1, username="admin", full_name="Ferry", role=permissions.ROLE_ADMIN
        ),
        OperatorOption(
            user_id=2,
            username="operator1",
            full_name="Operator Satu",
            role=permissions.ROLE_OPERATOR,
        ),
    ]


def test_operator_option_labels() -> None:
    option = _options()[0]

    assert option.role_label == "Administrator"
    assert option.subtitle == "Administrator \u2022 admin"
    assert option.initial == "F"


def test_operator_option_defaults_to_operator_role() -> None:
    option = OperatorOption(user_id=9, username="baru", full_name="Baru")

    assert option.role == permissions.ROLE_OPERATOR
    assert option.initial == "B"


def test_empty_full_name_uses_question_mark_initial() -> None:
    option = OperatorOption(user_id=9, username="kosong", full_name="   ")

    assert option.initial == "?"


def test_default_state_cannot_submit() -> None:
    state = AuthState()

    assert state.is_authenticated is False
    assert state.can_submit is False
    assert state.selected_operator is None
    assert state.screen_title == "Login Operator"
    assert "Tekan Enter" in state.screen_subtitle


def test_selection_and_password_are_required_to_submit() -> None:
    state = AuthState()
    state.set_operator_options(_options())

    state.select_operator(2)
    assert state.can_submit is False

    state.update_password("   ")
    assert state.can_submit is False

    state.update_password("Rahasia#2026")
    assert state.can_submit is True
    assert state.selected_operator is not None
    assert state.selected_operator.username == "operator1"


def test_selecting_operator_clears_the_error_message() -> None:
    state = AuthState()
    state.set_operator_options(_options())
    state.error_message = "Password salah. Silakan coba lagi."

    state.select_operator(1)

    assert state.error_message == ""
    assert state.selected_operator_id == 1


def test_reloading_options_drops_a_stale_selection() -> None:
    state = AuthState()
    state.set_operator_options(_options())
    state.select_operator(2)

    state.set_operator_options(_options()[:1])

    assert state.selected_operator_id is None
    assert state.find_operator(2) is None


def test_sign_in_populates_the_session_and_clears_secrets() -> None:
    state = AuthState()
    state.update_password("Rahasia#2026")
    state.error_message = "gagal"

    state.sign_in(
        user_id=1,
        username="admin",
        full_name="Ferry",
        role=permissions.ROLE_ADMIN,
    )

    assert state.is_authenticated is True
    assert state.current_role == permissions.ROLE_ADMIN
    assert state.role_label == "Administrator"
    assert state.display_name == "Ferry"
    assert state.can_access_settings is True
    assert state.password_input == ""
    assert state.error_message == ""
    assert state.success_message == "Selamat datang, Ferry."
    assert state.is_locked is False


def test_operator_role_cannot_access_settings() -> None:
    state = AuthState()

    state.sign_in(
        user_id=2,
        username="operator1",
        full_name="Operator Satu",
        role=permissions.ROLE_OPERATOR,
    )

    assert state.can_access_settings is False


def test_lock_keeps_the_previous_operator_for_display() -> None:
    state = AuthState()
    state.sign_in(
        user_id=2,
        username="operator1",
        full_name="Operator Satu",
        role=permissions.ROLE_OPERATOR,
    )
    state.select_operator(2)
    state.update_password("Rahasia#2026")

    state.lock()

    assert state.is_locked is True
    assert state.current_full_name == "Operator Satu"
    assert state.selected_operator_id is None
    assert state.password_input == ""
    assert state.screen_title == "Ganti Operator"
    assert "terkunci" in state.screen_subtitle
    assert state.success_message


def test_sign_out_forgets_everything() -> None:
    state = AuthState()
    state.set_operator_options(_options())
    state.select_operator(1)
    state.sign_in(
        user_id=1,
        username="admin",
        full_name="Ferry",
        role=permissions.ROLE_ADMIN,
    )

    state.sign_out()

    assert state.is_authenticated is False
    assert state.current_role == ""
    assert state.current_full_name == ""
    assert state.selected_operator_id is None
    assert state.password_input == ""
    assert state.is_locked is False


def test_register_failure_counts_attempts_and_wipes_password() -> None:
    state = AuthState()
    state.update_password("salah")

    state.register_failure("Password salah. Silakan coba lagi.")

    assert state.failed_attempts == 1
    assert state.error_message == "Password salah. Silakan coba lagi."
    assert state.password_input == ""

    state.sign_in(
        user_id=1,
        username="admin",
        full_name="Ferry",
        role=permissions.ROLE_ADMIN,
    )

    assert state.failed_attempts == 0


def test_authenticating_state_blocks_the_submit_button() -> None:
    state = AuthState()
    state.set_operator_options(_options())
    state.select_operator(1)
    state.update_password("Rahasia#2026")
    state.is_authenticating = True

    assert state.can_submit is False


def test_update_password_accepts_none() -> None:
    state = AuthState()

    state.update_password(None)

    assert state.password_input == ""


def test_clear_password_keeps_messages() -> None:
    state = AuthState()
    state.update_password("rahasia")
    state.error_message = "error"

    state.clear_password()

    assert state.password_input == ""
    assert state.error_message == "error"


def test_clear_messages_keeps_the_password() -> None:
    state = AuthState()
    state.update_password("rahasia")
    state.error_message = "error"
    state.success_message = "sukses"

    state.clear_messages()

    assert state.error_message == ""
    assert state.success_message == ""
    assert state.password_input == "rahasia"


def test_state_module_stays_pure_python() -> None:
    source = Path(auth_state.__file__).read_text(encoding="utf-8")

    assert "import flet" not in source
    assert "import sqlalchemy" not in source
    assert "from models" not in source

