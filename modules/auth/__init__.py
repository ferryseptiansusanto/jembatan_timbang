"""Authentication module.

Covers the login screen (quick operator selection plus password/PIN with Enter
submit) and the fast operator switch / lock screen that keeps the serial port
open. Four strict MVVC layers live here:

* ``auth_state.py`` - immutable-ish dataclass state, no ``flet``/``sqlalchemy``
* ``auth_logic.py`` - credential rules and audit trail, headless for ``pytest``
* ``auth_view.py`` - pure Flet 1.x rendering, delegates every event
* ``auth_coordinator.py`` - wires view/state/logic to ``core.AppCoordinator``
"""

from __future__ import annotations

from modules.auth.auth_coordinator import AuthCoordinator
from modules.auth.auth_logic import AuthLogic
from modules.auth.auth_state import AuthState, OperatorOption
from modules.auth.auth_view import AuthView

__all__ = [
    "AuthCoordinator",
    "AuthLogic",
    "AuthState",
    "AuthView",
    "OperatorOption",
]

