"""Reactive state of the authentication module.

``AuthState`` is a plain dataclass and therefore imports neither ``flet`` nor
``sqlalchemy`` (``.cline/rules/02-architecture-mvvc.md``). The plain text password
is kept in memory only for the duration of a login attempt and is wiped as soon as
the verification finishes, so it never reaches a log line or the database.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from core import permissions

__all__ = ["AuthState", "OperatorOption"]


@dataclass(slots=True)
class OperatorOption:
    """Minimal operator identity used by the quick selection list."""

    user_id: int
    username: str
    full_name: str
    role: str = permissions.ROLE_OPERATOR

    @property
    def role_label(self) -> str:
        """Indonesian label of the operator role."""
        return permissions.role_label(self.role)

    @property
    def subtitle(self) -> str:
        """Secondary line rendered under the full name."""
        return f"{self.role_label} \u2022 {self.username}"

    @property
    def initial(self) -> str:
        """First letter of the full name, used by the avatar placeholder."""
        return self.full_name.strip()[:1].upper() or "?"


@dataclass(slots=True)
class AuthState:
    """Everything the login and lock screens need to render."""

    app_version: str = ""
    operator_options: list[OperatorOption] = field(default_factory=list)
    selected_operator_id: int | None = None
    password_input: str = ""
    is_authenticating: bool = False
    error_message: str = ""
    success_message: str = ""
    failed_attempts: int = 0
    is_locked: bool = False
    current_user_id: int | None = None
    current_username: str = ""
    current_full_name: str = ""
    current_role: str = ""

    # ------------------------------------------------------------------
    # Derived values
    # ------------------------------------------------------------------
    @property
    def is_authenticated(self) -> bool:
        """``True`` once an operator session exists."""
        return self.current_user_id is not None

    @property
    def selected_operator(self) -> OperatorOption | None:
        """The operator currently highlighted on the screen."""
        return self.find_operator(self.selected_operator_id)

    @property
    def role_label(self) -> str:
        """Indonesian label of the authenticated role."""
        return permissions.role_label(self.current_role)

    @property
    def display_name(self) -> str:
        """Full name of the authenticated operator (empty when signed out)."""
        return self.current_full_name

    @property
    def can_access_settings(self) -> bool:
        """``True`` when the authenticated role may open Settings."""
        return permissions.can_access_settings(self.current_role)

    @property
    def can_submit(self) -> bool:
        """``True`` when the submit button may be pressed."""
        return (
            not self.is_authenticating
            and self.selected_operator_id is not None
            and bool(self.password_input.strip())
        )

    @property
    def screen_title(self) -> str:
        """Title of the currently rendered authentication screen."""
        return "Ganti Operator" if self.is_locked else "Login Operator"

    @property
    def screen_subtitle(self) -> str:
        """Subtitle explaining what the operator has to do."""
        if self.is_locked:
            return (
                "Sesi terkunci. Pilih operator dan masukkan password untuk "
                "melanjutkan shift."
            )
        return "Pilih operator, lalu masukkan password. Tekan Enter untuk masuk."


    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def find_operator(self, operator_id: int | None) -> OperatorOption | None:
        """Return the option with ``operator_id``, or ``None``."""
        if operator_id is None:
            return None
        for option in self.operator_options:
            if option.user_id == operator_id:
                return option
        return None

    def set_operator_options(self, options: list[OperatorOption]) -> None:
        """Replace the quick selection list and drop a stale selection."""
        self.operator_options = list(options)
        if self.find_operator(self.selected_operator_id) is None:
            self.selected_operator_id = None

    def select_operator(self, operator_id: int) -> None:
        """Highlight ``operator_id`` and clear the previous error message."""
        self.selected_operator_id = operator_id
        self.error_message = ""

    def update_password(self, value: str | None) -> None:
        """Store the password currently typed by the operator."""
        self.password_input = value or ""
        self.error_message = ""

    def clear_password(self) -> None:
        """Wipe the password from memory."""
        self.password_input = ""

    def clear_messages(self) -> None:
        """Clear the error and success messages."""
        self.error_message = ""
        self.success_message = ""

    def sign_in(
        self,
        user_id: int,
        username: str,
        full_name: str,
        role: str,
    ) -> None:
        """Store the authenticated operator and leave the lock screen."""
        self.current_user_id = user_id
        self.current_username = username
        self.current_full_name = full_name
        self.current_role = role
        self.is_locked = False
        self.is_authenticating = False
        self.failed_attempts = 0
        self.clear_password()
        self.clear_messages()
        self.success_message = f"Selamat datang, {full_name}."

    def sign_out(self) -> None:
        """Forget the authenticated operator entirely."""
        self.current_user_id = None
        self.current_username = ""
        self.current_full_name = ""
        self.current_role = ""
        self.is_locked = False
        self.is_authenticating = False
        self.selected_operator_id = None
        self.clear_password()
        self.clear_messages()

    def lock(self) -> None:
        """Lock the screen while keeping the previous operator for display."""
        self.is_locked = True
        self.selected_operator_id = None
        self.clear_password()
        self.clear_messages()
        self.success_message = "Layar dikunci. Pilih operator untuk melanjutkan."

    def register_failure(self, message: str) -> None:
        """Record a rejected login attempt."""
        self.failed_attempts += 1
        self.error_message = message
        self.clear_password()
