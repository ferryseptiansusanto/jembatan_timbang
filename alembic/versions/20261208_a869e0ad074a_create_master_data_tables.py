"""create master data tables

Creates the Task T2.1.1 master data schema (``20-1-app-blueprint.md``):

* ``vehicle_types`` - fleet type plus the standard empty weight (tare) range,
  guarded by three ``CHECK`` constraints,
* ``partners`` - customers/suppliers; ``PartnerType`` is rendered as
  ``VARCHAR(20)`` with a ``CHECK`` constraint (``native_enum=False``) so
  ``downgrade()`` only drops tables instead of a native PostgreSQL ``ENUM``,
* ``vehicles`` - normalised plate number (capital letters/digits only, enforced
  by a ``CHECK``), standard tare, and optional links to ``vehicle_types`` and
  ``partners`` with ``ondelete="SET NULL"``,
* ``materials`` - weighed goods and the unit shown on the ticket.

Revision ID: a869e0ad074a
Revises: ac8d5408c828
Create Date: 2026-12-08 07:48:24.296319
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a869e0ad074a"
down_revision: str | Sequence[str] | None = "ac8d5408c828"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PARTNER_TYPE_ENUM = sa.Enum(
    "CUSTOMER",
    "SUPPLIER",
    "BOTH",
    name="partner_type",
    native_enum=False,
    create_constraint=True,
    length=20,
)

AUDIT_COLUMNS = (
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


def upgrade() -> None:
    """Create the four master data tables and their indexes."""
    op.create_table(
        "materials",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "code",
            sa.String(length=20),
            nullable=False,
            comment="Kode unik material, contoh MTL-001.",
        ),
        sa.Column(
            "name",
            sa.String(length=120),
            nullable=False,
            comment="Nama material/barang yang ditimbang.",
        ),
        sa.Column(
            "unit",
            sa.String(length=20),
            server_default="kg",
            nullable=False,
            comment="Satuan yang tampil pada tiket, contoh kg atau ton.",
        ),
        *AUDIT_COLUMNS,
        sa.PrimaryKeyConstraint("id", name=op.f("pk_materials")),
        sa.UniqueConstraint("code", name=op.f("uq_materials_code")),
    )
    op.create_index(
        op.f("ix_materials_name"), "materials", ["name"], unique=False
    )

    op.create_table(
        "partners",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "code",
            sa.String(length=20),
            nullable=False,
            comment="Kode unik relasi, contoh CUST-001.",
        ),
        sa.Column(
            "name",
            sa.String(length=120),
            nullable=False,
            comment="Nama perusahaan atau perorangan.",
        ),
        sa.Column(
            "partner_type",
            PARTNER_TYPE_ENUM,
            server_default="BOTH",
            nullable=False,
            comment="Jenis relasi: CUSTOMER, SUPPLIER, atau BOTH.",
        ),
        sa.Column(
            "address",
            sa.String(length=255),
            nullable=True,
            comment="Alamat relasi (opsional).",
        ),
        *AUDIT_COLUMNS,
        sa.PrimaryKeyConstraint("id", name=op.f("pk_partners")),
        sa.UniqueConstraint("code", name=op.f("uq_partners_code")),
    )
    op.create_index(op.f("ix_partners_name"), "partners", ["name"], unique=False)
    op.create_index(
        op.f("ix_partners_partner_type"),
        "partners",
        ["partner_type"],
        unique=False,
    )

    op.create_table(
        "vehicle_types",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "name",
            sa.String(length=60),
            nullable=False,
            comment="Nama jenis armada, contoh Tronton atau Colt Diesel.",
        ),
        sa.Column(
            "min_tare_kg",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
            comment="Batas bawah berat kosong standar (kg).",
        ),
        sa.Column(
            "max_tare_kg",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("30000.00"),
            nullable=False,
            comment="Batas atas berat kosong standar (kg).",
        ),
        *AUDIT_COLUMNS,
        sa.CheckConstraint(
            "max_tare_kg >= 0",
            name=op.f("ck_vehicle_types_max_tare_non_negative"),
        ),
        sa.CheckConstraint(
            "max_tare_kg >= min_tare_kg",
            name=op.f("ck_vehicle_types_tare_range_ordered"),
        ),
        sa.CheckConstraint(
            "min_tare_kg >= 0",
            name=op.f("ck_vehicle_types_min_tare_non_negative"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_types")),
        sa.UniqueConstraint("name", name=op.f("uq_vehicle_types_name")),
    )

    op.create_table(
        "vehicles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "plate_number",
            sa.String(length=12),
            nullable=False,
            comment=(
                "Nomor polisi ternormalisasi: kapital, tanpa spasi/tanda baca."
            ),
        ),
        sa.Column(
            "vehicle_type_id",
            sa.Integer(),
            nullable=True,
            comment="Jenis armada; NULL bila belum ditentukan.",
        ),
        sa.Column(
            "standard_tare_kg",
            sa.Numeric(precision=12, scale=2),
            nullable=True,
            comment="Berat tara standar historis (kg); NULL bila belum diketahui.",
        ),
        sa.Column(
            "default_partner_id",
            sa.Integer(),
            nullable=True,
            comment="Relasi default kendaraan ini; NULL bila belum ditentukan.",
        ),
        *AUDIT_COLUMNS,
        sa.CheckConstraint(
            "length(plate_number) BETWEEN 3 AND 12",
            name=op.f("ck_vehicles_plate_number_length"),
        ),
        sa.CheckConstraint(
            "plate_number = upper(plate_number)",
            name=op.f("ck_vehicles_plate_number_upper"),
        ),
        sa.ForeignKeyConstraint(
            ["default_partner_id"],
            ["partners.id"],
            name=op.f("fk_vehicles_default_partner_id_partners"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_type_id"],
            ["vehicle_types.id"],
            name=op.f("fk_vehicles_vehicle_type_id_vehicle_types"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicles")),
    )
    op.create_index(
        op.f("ix_vehicles_default_partner_id"),
        "vehicles",
        ["default_partner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vehicles_plate_number"),
        "vehicles",
        ["plate_number"],
        unique=True,
    )
    op.create_index(
        op.f("ix_vehicles_vehicle_type_id"),
        "vehicles",
        ["vehicle_type_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop the master data tables in reverse dependency order."""
    op.drop_index(op.f("ix_vehicles_vehicle_type_id"), table_name="vehicles")
    op.drop_index(op.f("ix_vehicles_plate_number"), table_name="vehicles")
    op.drop_index(op.f("ix_vehicles_default_partner_id"), table_name="vehicles")
    op.drop_table("vehicles")
    op.drop_table("vehicle_types")
    op.drop_index(op.f("ix_partners_partner_type"), table_name="partners")
    op.drop_index(op.f("ix_partners_name"), table_name="partners")
    op.drop_table("partners")
    op.drop_index(op.f("ix_materials_name"), table_name="materials")
    op.drop_table("materials")
