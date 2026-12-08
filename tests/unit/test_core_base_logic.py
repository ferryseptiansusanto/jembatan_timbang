"""Unit tests for ``core.base_logic`` (Task 0.2.1).

Covers the happy path (commit + returned value), the edge cases (state without the
message attributes) and the negative cases (``ValueError``, ``IntegrityError``, and
an unreachable database).
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from core import base_logic
from core.base_logic import (
    INTEGRITY_ERROR_MESSAGE,
    READ_ERROR_MESSAGE,
    BaseLogic,
)
from core.exceptions import DatabaseError


@dataclass
class FakeState:
    """Minimal state exposing the two message slots."""

    error_message: str = ""
    success_message: str = ""


class FakeSession:
    """Session double recording commits and rollbacks."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.queries = 0
        self._error = error

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def execute(self, *args: object, **kwargs: object) -> str:
        self.queries += 1
        if self.queries == 1 and self._error is None:
            return "ok"
        raise self._error or SQLAlchemyError("boom")


def test_mutate_commits_and_returns_the_result() -> None:
    state = FakeState()
    session = FakeSession()
    logic = BaseLogic(state, session)  # type: ignore[arg-type]

    result = logic._mutate(lambda active: 42)

    assert result == 42
    assert session.commits == 1
    assert session.rollbacks == 0
    assert state.error_message == ""


def test_mutate_rolls_back_and_publishes_the_value_error() -> None:
    state = FakeState()
    session = FakeSession()
    logic = BaseLogic(state, session)  # type: ignore[arg-type]

    def reject(active: FakeSession) -> None:
        raise ValueError("Berat bersih tidak boleh negatif.")

    result = logic._mutate(reject)

    assert result is None
    assert session.rollbacks == 1
    assert session.commits == 0
    assert state.error_message == "Berat bersih tidak boleh negatif."


def test_mutate_translates_integrity_error_to_friendly_message() -> None:
    state = FakeState()
    session = FakeSession()
    logic = BaseLogic(state, session)  # type: ignore[arg-type]

    def duplicate(active: FakeSession) -> None:
        raise IntegrityError("INSERT", {}, Exception("uq_users_username"))

    result = logic._mutate(duplicate)

    assert result is None
    assert session.rollbacks == 1
    assert state.error_message == INTEGRITY_ERROR_MESSAGE
    assert "aturan database" in state.error_message


def test_mutate_reraises_unexpected_errors() -> None:
    state = FakeState()
    session = FakeSession()
    logic = BaseLogic(state, session)  # type: ignore[arg-type]

    def explode(active: FakeSession) -> None:
        raise RuntimeError("bug tak terduga")

    with pytest.raises(RuntimeError):
        logic._mutate(explode)

    assert state.error_message == ""


def test_mutate_without_state_does_not_crash() -> None:
    session = FakeSession()
    logic = BaseLogic(None, session)  # type: ignore[arg-type]

    def reject(active: FakeSession) -> None:
        raise ValueError("ditolak")

    assert logic._mutate(reject) is None


def test_read_returns_the_query_result() -> None:
    session = FakeSession()
    logic = BaseLogic(None, session)  # type: ignore[arg-type]

    assert logic._read(lambda active: ["row"]) == ["row"]
    assert session.commits == 0


def test_read_translates_database_failures() -> None:
    session = FakeSession(error=SQLAlchemyError("connection reset"))
    logic = BaseLogic(None, session)  # type: ignore[arg-type]

    with pytest.raises(DatabaseError) as excinfo:
        logic._read(lambda active: active.execute("SELECT 1"))

    assert str(excinfo.value) == READ_ERROR_MESSAGE


def test_state_helpers_write_messages() -> None:
    state = FakeState()
    logic = BaseLogic(state)

    logic._set_error("gagal")
    assert state.error_message == "gagal"

    logic._set_success("berhasil")
    assert state.success_message == "berhasil"

    logic._clear_messages()
    assert state.error_message == ""
    assert state.success_message == ""


def test_state_helpers_ignore_unknown_attributes() -> None:
    logic = BaseLogic(object())

    logic._set_error("gagal")
    logic._set_success("berhasil")
    logic._clear_messages()


def test_injected_session_is_exposed_and_reused() -> None:
    session = FakeSession()
    logic = BaseLogic(None, session)  # type: ignore[arg-type]

    assert logic.session is session
    logic._mutate(lambda active: active.commit())

    assert session.commits == 2


def test_mutate_uses_a_scoped_session_when_none_is_injected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scoped = FakeSession()

    @contextmanager
    def fake_scope() -> Iterator[FakeSession]:
        yield scoped

    monkeypatch.setattr(base_logic, "session_scope", fake_scope)
    state = FakeState()
    logic = BaseLogic(state)

    result = logic._mutate(lambda active: "selesai")

    assert result == "selesai"
    assert state.error_message == ""


def test_scoped_mutation_translates_integrity_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @contextmanager
    def fake_scope() -> Iterator[FakeSession]:
        yield FakeSession()

    monkeypatch.setattr(base_logic, "session_scope", fake_scope)
    state = FakeState()
    logic = BaseLogic(state)

    def duplicate(active: FakeSession) -> None:
        raise IntegrityError("INSERT", {}, Exception("uq_users_username"))

    assert logic._mutate(duplicate) is None
    assert state.error_message == INTEGRITY_ERROR_MESSAGE


def test_read_uses_a_scoped_session_when_none_is_injected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scoped = FakeSession()

    @contextmanager
    def fake_scope() -> Iterator[FakeSession]:
        yield scoped

    monkeypatch.setattr(base_logic, "session_scope", fake_scope)
    logic = BaseLogic()

    assert logic._read(lambda active: active.execute("SELECT 1")) == "ok"
