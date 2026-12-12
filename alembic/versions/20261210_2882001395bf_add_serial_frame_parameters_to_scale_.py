"""add serial frame parameters to scale_configs

Adds the UART framing of the weighbridge indicator to ``scale_configs`` so an
indicator that does not stream 8-N-1 (for example the legacy 7-E-1 devices) can
be read without patching the code:

* ``data_bits`` - 5 until 8, default 8,
* ``parity`` - ``N``/``E``/``O``/``M``/``S``, default ``N``,
* ``stop_bits`` - ``1``/``1.5``/``2``, default ``1``,
* ``flow_control`` - ``NONE``/``XONXOFF``/``RTSCTS``/``DSRDTR``, default ``NONE``.

Every column is ``NOT NULL`` with a ``server_default`` so the existing rows are
backfilled with the previous hardcoded frame (8-N-1, no handshake). The matching
``CHECK`` constraints keep the stored values inside the pyserial range.

Revision ID: 2882001395bf
Revises: c3d4e5f6a7b8
Create Date: 2026-12-10 06:34:59.640921
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2882001395bf"
down_revision: str | Sequence[str] | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the four UART framing columns plus their range checks."""
    op.add_column(
        "scale_configs",
        sa.Column(
            "data_bits",
            sa.Integer(),
            server_default=sa.text("8"),
            nullable=False,
            comment=(
                "Jumlah data bit per karakter (5-8); indikator 7-E-1 memakai 7."
            ),
        ),
    )
    op.add_column(
        "scale_configs",
        sa.Column(
            "parity",
            sa.String(length=1),
            server_default="N",
            nullable=False,
            comment=(
                "Parity UART: N (none), E (even), O (odd), M (mark), S (space)."
            ),
        ),
    )
    op.add_column(
        "scale_configs",
        sa.Column(
            "stop_bits",
            sa.String(length=3),
            server_default="1",
            nullable=False,
            comment="Stop bit: '1', '1.5' (hanya 5 data bit), atau '2'.",
        ),
    )
    op.add_column(
        "scale_configs",
        sa.Column(
            "flow_control",
            sa.String(length=10),
            server_default="NONE",
            nullable=False,
            comment="Flow control serial: NONE, XONXOFF, RTSCTS, atau DSRDTR.",
        ),
    )

    op.create_check_constraint(
        op.f("ck_scale_configs_data_bits_range"),
        "scale_configs",
        "data_bits BETWEEN 5 AND 8",
    )
    op.create_check_constraint(
        op.f("ck_scale_configs_parity_known"),
        "scale_configs",
        "parity IN ('N', 'E', 'O', 'M', 'S')",
    )
    op.create_check_constraint(
        op.f("ck_scale_configs_stop_bits_known"),
        "scale_configs",
        "stop_bits IN ('1', '1.5', '2')",
    )
    op.create_check_constraint(
        op.f("ck_scale_configs_flow_control_known"),
        "scale_configs",
        "flow_control IN ('NONE', 'XONXOFF', 'RTSCTS', 'DSRDTR')",
    )


def downgrade() -> None:
    """Drop the framing checks and the four framing columns."""
    op.drop_constraint(
        op.f("ck_scale_configs_flow_control_known"),
        "scale_configs",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_scale_configs_stop_bits_known"),
        "scale_configs",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_scale_configs_parity_known"),
        "scale_configs",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_scale_configs_data_bits_range"),
        "scale_configs",
        type_="check",
    )
    op.drop_column("scale_configs", "flow_control")
    op.drop_column("scale_configs", "stop_bits")
    op.drop_column("scale_configs", "parity")
    op.drop_column("scale_configs", "data_bits")
