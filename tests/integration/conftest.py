"""Fixtures shared by the integration test package.

Database isolation (transaction rollback) lives in ``tests/conftest.py``; this
module only guarantees that the test database schema is up to date before every
integration case, because the Alembic tests intentionally downgrade it to
``base`` and would otherwise make the model tests order dependent.
"""

from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config


@pytest.fixture(autouse=True)
def ensure_schema_at_head(alembic_config: Config) -> None:
    """Apply every revision before each integration test runs."""
    command.upgrade(alembic_config, "head")
