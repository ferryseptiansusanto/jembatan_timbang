"""Integration tests for the standard Alembic workflow (Task 0.1.1 / 0.1.2).

The first real revision (``ac8d5408c828``) is created by Task 0.1.2, so these
tests now verify that ``upgrade head`` builds the three core tables and that
``downgrade base`` removes them symmetrically.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect

pytestmark = pytest.mark.integration

CORE_TABLES = {"users", "scale_configs", "audit_logs"}


@pytest.fixture(autouse=True)
def _leave_database_at_head(alembic_config: Config) -> Iterator[None]:
    """Re-apply the head revision after each case (they may downgrade)."""
    yield
    command.upgrade(alembic_config, "head")


def test_script_directory_has_no_branching_heads(alembic_config: Config) -> None:
    script = ScriptDirectory.from_config(alembic_config)

    assert len(script.get_heads()) == 1


def test_head_revision_creates_core_tables(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    tables = set(inspect(db_engine).get_table_names())

    assert CORE_TABLES <= tables
    assert "alembic_version" in tables


def test_upgrade_head_is_idempotent(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.upgrade(alembic_config, "head")


def test_downgrade_base_removes_core_tables(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    remaining = set(inspect(db_engine).get_table_names())

    assert CORE_TABLES.isdisjoint(remaining)


def test_upgrade_after_downgrade_restores_the_schema(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")

    assert CORE_TABLES <= set(inspect(db_engine).get_table_names())


def test_users_table_matches_the_model(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    columns = {column["name"] for column in inspect(db_engine).get_columns("users")}

    assert columns == {
        "id",
        "username",
        "full_name",
        "password_hash",
        "pin_hash",
        "role",
        "is_active",
        "created_at",
        "updated_at",
    }

