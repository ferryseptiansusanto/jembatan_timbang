"""Shared base class for every MVVC ``*_logic.py`` layer.

``BaseLogic`` centralises the two operations every Logic layer needs:

* :meth:`BaseLogic._read` - run a ``select(...)`` query inside a session scope and
  translate connection failures into :class:`core.exceptions.DatabaseError`.
* :meth:`BaseLogic._mutate` - run a write operation, commit on success, roll back
  automatically on ``ValueError`` or ``sqlalchemy.exc.IntegrityError``, and push a
  friendly Indonesian message into ``state.error_message``.

The class never imports ``flet`` or ``modules.*`` so the Logic layer stays 100%
headless for ``pytest`` (``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from core.database import session_scope
from core.exceptions import DatabaseError

logger = logging.getLogger(__name__)

__all__ = ["BaseLogic"]

T = TypeVar("T")

INTEGRITY_ERROR_MESSAGE = (
    "Data gagal disimpan karena melanggar aturan database. "
    "Periksa kembali data yang dimasukkan."
)
READ_ERROR_MESSAGE = (
    "Gagal membaca data dari database. Periksa koneksi jaringan ke server."
)


class BaseLogic:
    """Base class holding the transactional helpers of a Logic layer."""

    def __init__(
        self,
        state: Any | None = None,
        session: Session | None = None,
    ) -> None:
        self.state = state
        self._session = session

    # ------------------------------------------------------------------
    # Session handling
    # ------------------------------------------------------------------
    @property
    def session(self) -> Session | None:
        """The externally injected session (``None`` in production)."""
        return self._session

    @contextmanager
    def _open_session(self) -> Iterator[Session]:
        """Yield a session: injected one when present, else a scoped one."""
        if self._session is not None:
            yield self._session
            return
        with session_scope() as session:
            yield session

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------
    def _update_state(self, attribute: str, value: str) -> None:
        """Set ``state.<attribute>`` when the state exposes it."""
        if self.state is None or not hasattr(self.state, attribute):
            return
        setattr(self.state, attribute, value)

    def _set_error(self, message: str) -> None:
        """Publish an Indonesian error message on the state."""
        self._update_state("error_message", message)

    def _set_success(self, message: str) -> None:
        """Publish an Indonesian success message on the state."""
        self._update_state("success_message", message)

    def _clear_messages(self) -> None:
        """Clear both the error and the success message."""
        self._set_error("")
        self._set_success("")

    # ------------------------------------------------------------------
    # Query helper
    # ------------------------------------------------------------------
    def _read(self, operation: Callable[[Session], T]) -> T:
        """Run a read only ``operation`` and translate connection failures."""
        try:
            with self._open_session() as session:
                return operation(session)
        except SQLAlchemyError as exc:
            logger.warning(
                "Pembacaan database gagal: %s", exc.__class__.__name__
            )
            raise DatabaseError(READ_ERROR_MESSAGE) from exc

    # ------------------------------------------------------------------
    # Mutation helper
    # ------------------------------------------------------------------
    def _mutate(self, operation: Callable[[Session], T]) -> T | None:
        """Run a write ``operation``; return ``None`` when it is rejected.

        ``ValueError`` (business rule) and ``IntegrityError`` (database
        constraint) roll the transaction back and fill ``state.error_message``;
        every other exception is re-raised so unexpected bugs stay visible.
        """
        if self._session is not None:
            session = self._session
            try:
                result = operation(session)
                session.commit()
                return result
            except (ValueError, IntegrityError) as exc:
                session.rollback()
                self._handle_mutation_error(exc)
                return None

        try:
            with session_scope() as session:
                return operation(session)
        except (ValueError, IntegrityError) as exc:
            self._handle_mutation_error(exc)
            return None

    def _handle_mutation_error(self, exc: ValueError | IntegrityError) -> None:
        """Translate a rejected mutation into an Indonesian state message."""
        if isinstance(exc, IntegrityError):
            logger.warning(
                "IntegrityError saat menyimpan data: %s", exc.__class__.__name__
            )
            self._set_error(INTEGRITY_ERROR_MESSAGE)
            return
        message = str(exc).strip() or "Data yang dimasukkan tidak valid."
        self._set_error(message)
