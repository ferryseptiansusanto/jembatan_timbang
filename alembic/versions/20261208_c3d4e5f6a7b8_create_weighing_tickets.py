"""create weighing tickets

Creates the Task T3.2.1 transaction schema (``20-1``/``20-2``):

* ``weighing_tickets`` - one row per two stage weighing transaction with the
  Surat Jalan (DO) data (``do_number``, ``supplier_weight``, ``weight_variance``,
  ``do_photo_path``), the CCTV snapshot paths, the gross/tare/net result and the
  operator audit trail,
* ``uq_weighing_tickets_open_plate`` - partial unique index on ``plate_number``
  restricted to ``status = 'OPEN'`` so a plate never holds two open tickets,
* every weight column uses ``Numeric(12, 2)`` (never ``float``) and both enums
  are rendered as ``VARCHAR`` + ``CHECK`` (``native_enum=False``) so
  ``downgrade()`` only has to drop the table instead of a PostgreSQL ``ENUM``.

Revision ID: c3d4e5f6a7b8
Revises: a869e0ad074a
Create Date: 2026-12-08 09:15:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "a869e0ad074a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TICKET_STATUS_ENUM = sa.Enum(
    "OPEN",
    "CLOSED",
    "VOID",
    name="ticket_status",
    native_enum=False,
    create_constraint=True,
    length=20,
)
FLOW_TYPE_ENUM = sa.Enum(
    "IN",
    "OUT",
    "ZERO_NET",
    name="flow_type",
    native_enum=False,
    create_constraint=True,
    length=20,
)


def _audit_columns() -> tuple[sa.Column, ...]:
    """Return the shared ``created_at`` / ``updated_at`` pair."""
    return (
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="Waktu data dibuat (zona waktu server).",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="Waktu data terakhir diubah (zona waktu server).",
        ),
    )


def _weight_column(name: str, comment: str) -> sa.Column:
    """Return a nullable ``Numeric(12, 2)`` weight column."""
    return sa.Column(
        name,
        sa.Numeric(precision=12, scale=2),
        nullable=True,
        comment=comment,
    )


def upgrade() -> None:
    """Create the ``weighing_tickets`` table and its indexes."""
    op.create_table(
        "weighing_tickets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "ticket_no",
            sa.String(length=20),
            nullable=False,
            comment="Nomor tiket unik berformat WB-YYYYMMDD-XXXX.",
        ),
        sa.Column(
            "plate_number",
            sa.String(length=12),
            nullable=False,
            comment="Nomor polisi ternormalisasi: kapital, tanpa spasi/tanda baca.",
        ),
        sa.Column(
            "driver_name",
            sa.String(length=120),
            nullable=True,
            comment="Nama pengemudi; opsional.",
        ),
        sa.Column(
            "partner_id",
            sa.Integer(),
            nullable=True,
            comment="Customer/supplier terkait; NULL bila belum ditentukan.",
        ),
        sa.Column(
            "material_id",
            sa.Integer(),
            nullable=True,
            comment="Material/barang yang ditimbang; NULL bila belum ditentukan.",
        ),
        sa.Column(
            "do_number",
            sa.String(length=50),
            nullable=True,
            comment="Nomor Surat Jalan (DO) dari vendor/customer.",
        ),
        _weight_column("supplier_weight", "Berat tercantum pada Surat Jalan (kg)."),
        _weight_column(
            "weight_variance",
            "Netto - berat Surat Jalan (kg); negatif berarti susut.",
        ),
        sa.Column(
            "do_photo_path",
            sa.String(length=255),
            nullable=True,
            comment="Path relatif foto Surat Jalan di dalam BASE_IMAGE_URL.",
        ),
        sa.Column(
            "cctv_in_path",
            sa.String(length=255),
            nullable=True,
            comment="Path relatif snapshot CCTV Timbang 1 (diisi Task T4.1.1).",
        ),
        sa.Column(
            "cctv_out_path",
            sa.String(length=255),
            nullable=True,
            comment="Path relatif snapshot CCTV Timbang 2 (diisi Task T4.1.1).",
        ),
        _weight_column("weight_1", "Berat Timbang 1 (kg)."),
        sa.Column(
            "time_1",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="Waktu Timbang 1 (zona waktu server).",
        ),
        _weight_column("weight_2", "Berat Timbang 2 (kg)."),
        sa.Column(
            "time_2",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="Waktu Timbang 2 (zona waktu server).",
        ),
        _weight_column("gross_weight", "Bruto = max(weight_1, weight_2) dalam kg."),
        _weight_column("tare_weight", "Tara = min(weight_1, weight_2) dalam kg."),
        _weight_column("net_weight", "Netto = bruto - tara dalam kg."),
        sa.Column(
            "flow_type",
            FLOW_TYPE_ENUM,
            nullable=True,
            comment="IN (bongkar), OUT (muat), atau ZERO_NET (batal muat).",
        ),
        sa.Column(
            "status",
            TICKET_STATUS_ENUM,
            server_default="OPEN",
            nullable=False,
            comment="Status tiket: OPEN, CLOSED, atau VOID.",
        ),
        sa.Column(
            "is_zero_net",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="True bila tiket ditutup sebagai Batal Muat (Task T3.3.1).",
        ),
        sa.Column(
            "is_manual_weight",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="True bila berat diisi manual tanpa indikator.",
        ),
        sa.Column(
            "operator_in_id",
            sa.Integer(),
            nullable=True,
            comment="Operator yang menangani Timbang 1.",
        ),
        sa.Column(
            "operator_out_id",
            sa.Integer(),
            nullable=True,
            comment="Operator yang menangani Timbang 2.",
        ),
        sa.Column(
            "override_by",
            sa.Integer(),
            nullable=True,
            comment="Supervisor/Admin yang mengotorisasi override (Task T3.3.1).",
        ),
        sa.Column(
            "void_reason",
            sa.String(length=255),
            nullable=True,
            comment="Alasan pembatalan tiket (wajib saat status VOID).",
        ),
        *_audit_columns(),
        sa.CheckConstraint(
            "plate_number = upper(plate_number)",
            name=op.f("ck_weighing_tickets_plate_number_upper"),
        ),
        sa.CheckConstraint(
            "length(plate_number) BETWEEN 3 AND 12",
            name=op.f("ck_weighing_tickets_plate_number_length"),
        ),
        sa.CheckConstraint(
            "weight_1 IS NULL OR weight_1 >= 0",
            name=op.f("ck_weighing_tickets_weight_1_non_negative"),
        ),
        sa.CheckConstraint(
            "weight_2 IS NULL OR weight_2 >= 0",
            name=op.f("ck_weighing_tickets_weight_2_non_negative"),
        ),
        sa.CheckConstraint(
            "gross_weight IS NULL OR gross_weight >= 0",
            name=op.f("ck_weighing_tickets_gross_weight_non_negative"),
        ),
        sa.CheckConstraint(
            "tare_weight IS NULL OR tare_weight >= 0",
            name=op.f("ck_weighing_tickets_tare_weight_non_negative"),
        ),
        sa.CheckConstraint(
            "net_weight IS NULL OR net_weight >= 0",
            name=op.f("ck_weighing_tickets_net_weight_non_negative"),
        ),
        sa.CheckConstraint(
            "gross_weight IS NULL OR tare_weight IS NULL "
            "OR net_weight IS NULL "
            "OR net_weight = gross_weight - tare_weight",
            name=op.f("ck_weighing_tickets_net_weight_consistent"),
        ),
        sa.CheckConstraint(
            "status <> 'VOID' OR void_reason IS NOT NULL",
            name=op.f("ck_weighing_tickets_void_reason_required"),
        ),
        sa.ForeignKeyConstraint(
            ["material_id"],
            ["materials.id"],
            name=op.f("fk_weighing_tickets_material_id_materials"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["operator_in_id"],
            ["users.id"],
            name=op.f("fk_weighing_tickets_operator_in_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["operator_out_id"],
            ["users.id"],
            name=op.f("fk_weighing_tickets_operator_out_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["override_by"],
            ["users.id"],
            name=op.f("fk_weighing_tickets_override_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["partner_id"],
            ["partners.id"],
            name=op.f("fk_weighing_tickets_partner_id_partners"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_weighing_tickets")),
        sa.UniqueConstraint("ticket_no", name=op.f("uq_weighing_tickets_ticket_no")),
    )
    op.create_index(
        op.f("ix_weighing_tickets_created_at"),
        "weighing_tickets",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_tickets_material_id"),
        "weighing_tickets",
        ["material_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_tickets_operator_in_id"),
        "weighing_tickets",
        ["operator_in_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_tickets_operator_out_id"),
        "weighing_tickets",
        ["operator_out_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_tickets_override_by"),
        "weighing_tickets",
        ["override_by"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_tickets_partner_id"),
        "weighing_tickets",
        ["partner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_tickets_plate_number"),
        "weighing_tickets",
        ["plate_number"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_tickets_plate_number_status"),
        "weighing_tickets",
        ["plate_number", "status"],
        unique=False,
    )
    op.create_index(
        op.f("uq_weighing_tickets_open_plate"),
        "weighing_tickets",
        ["plate_number"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
        sqlite_where=sa.text("status = 'OPEN'"),
    )


def downgrade() -> None:
    """Drop the indexes and the ``weighing_tickets`` table again."""
    op.drop_index(
        op.f("uq_weighing_tickets_open_plate"),
        table_name="weighing_tickets",
        postgresql_where=sa.text("status = 'OPEN'"),
        sqlite_where=sa.text("status = 'OPEN'"),
    )
    op.drop_index(
        op.f("ix_weighing_tickets_plate_number_status"),
        table_name="weighing_tickets",
    )
    op.drop_index(
        op.f("ix_weighing_tickets_plate_number"),
        table_name="weighing_tickets",
    )
    op.drop_index(
        op.f("ix_weighing_tickets_partner_id"),
        table_name="weighing_tickets",
    )
    op.drop_index(
        op.f("ix_weighing_tickets_override_by"),
        table_name="weighing_tickets",
    )
    op.drop_index(
        op.f("ix_weighing_tickets_operator_out_id"),
        table_name="weighing_tickets",
    )
    op.drop_index(
        op.f("ix_weighing_tickets_operator_in_id"),
        table_name="weighing_tickets",
    )
    op.drop_index(
        op.f("ix_weighing_tickets_material_id"),
        table_name="weighing_tickets",
    )
    op.drop_index(
        op.f("ix_weighing_tickets_created_at"),
        table_name="weighing_tickets",
    )
    op.drop_table("weighing_tickets")
