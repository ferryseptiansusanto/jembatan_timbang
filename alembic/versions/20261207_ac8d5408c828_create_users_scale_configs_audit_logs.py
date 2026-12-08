"""create users, scale_configs, and audit_logs tables

Creates the Task 0.1.2 core schema:

* ``users`` — accounts with ``UserRole`` rendered as ``VARCHAR(20)`` plus a
  ``CHECK`` constraint (``native_enum=False``), so ``downgrade()`` only drops
  tables instead of also dropping a native PostgreSQL ``ENUM`` type.
* ``scale_configs`` — serial port, 2 layer load cell calibration, image storage
  URL, and CCTV/gate/RFID-ANPR plugin settings.
* ``audit_logs`` — append only audit trail; ``user_id`` uses ``SET NULL`` so the
  history survives account removal.

Revision ID: ac8d5408c828
Revises:
Create Date: 2026-12-07 10:25:21.808917
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ac8d5408c828"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USER_ROLE_ENUM = sa.Enum(
    "ADMIN",
    "SUPERVISOR",
    "OPERATOR",
    name="user_role",
    native_enum=False,
    create_constraint=True,
    length=20,
)


def upgrade() -> None:
    """Create the three core tables."""
    op.create_table(
        "scale_configs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "com_port",
            sa.String(length=20),
            server_default="COM1",
            nullable=False,
            comment="Nama port serial indikator timbangan, contoh COM3.",
        ),
        sa.Column(
            "baudrate",
            sa.Integer(),
            server_default=sa.text("9600"),
            nullable=False,
            comment="Baudrate komunikasi serial indikator.",
        ),
        sa.Column(
            "zero_band_kg",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
            comment="Ambang berat yang dianggap nol (kg).",
        ),
        sa.Column(
            "stability_tolerance_kg",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("10.00"),
            nullable=False,
            comment="Fluktuasi maksimum agar berat dinyatakan stabil (kg).",
        ),
        sa.Column(
            "loadcell_count",
            sa.Integer(),
            server_default=sa.text("4"),
            nullable=False,
            comment="Jumlah load cell terpasang pada jembatan timbang.",
        ),
        sa.Column(
            "loadcell_capacity_kg",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("50000.00"),
            nullable=False,
            comment="Kapasitas satu load cell (kg).",
        ),
        sa.Column(
            "loadcell_error_percent",
            sa.Numeric(precision=14, scale=4),
            server_default=sa.text("0.1000"),
            nullable=False,
            comment="Toleransi galat load cell dalam persen.",
        ),
        sa.Column(
            "min_net_weight_kg",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("50.00"),
            nullable=False,
            comment="Berat bersih minimum agar tiket dianggap sah (kg).",
        ),
        sa.Column(
            "base_image_url",
            sa.String(length=255),
            nullable=True,
            comment="Direktori/NAS foto; database hanya menyimpan path relatif.",
        ),
        sa.Column(
            "cctv_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="Aktifkan snapshot CCTV saat penimbangan.",
        ),
        sa.Column(
            "cctv_in_url",
            sa.String(length=255),
            nullable=True,
            comment="URL snapshot CCTV arah masuk.",
        ),
        sa.Column(
            "cctv_out_url",
            sa.String(length=255),
            nullable=True,
            comment="URL snapshot CCTV arah keluar.",
        ),
        sa.Column(
            "gate_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="Aktifkan pengendalian barrier gate otomatis.",
        ),
        sa.Column(
            "gate_endpoint_url",
            sa.String(length=255),
            nullable=True,
            comment="Endpoint HTTP barrier gate.",
        ),
        sa.Column(
            "rfid_anpr_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="Aktifkan RFID/ANPR untuk auto-suggest plat nomor.",
        ),
        sa.Column(
            "rfid_anpr_endpoint",
            sa.String(length=255),
            nullable=True,
            comment="Endpoint HTTP layanan RFID/ANPR.",
        ),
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
        sa.CheckConstraint(
            "baudrate > 0", name=op.f("ck_scale_configs_baudrate_positive")
        ),
        sa.CheckConstraint(
            "loadcell_capacity_kg > 0",
            name=op.f("ck_scale_configs_loadcell_capacity_positive"),
        ),
        sa.CheckConstraint(
            "loadcell_count > 0",
            name=op.f("ck_scale_configs_loadcell_count_positive"),
        ),
        sa.CheckConstraint(
            "loadcell_error_percent >= 0",
            name=op.f("ck_scale_configs_loadcell_error_percent_non_negative"),
        ),
        sa.CheckConstraint(
            "min_net_weight_kg >= 0",
            name=op.f("ck_scale_configs_min_net_weight_non_negative"),
        ),
        sa.CheckConstraint(
            "stability_tolerance_kg >= 0",
            name=op.f("ck_scale_configs_stability_tolerance_non_negative"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scale_configs")),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "username",
            sa.String(length=50),
            nullable=False,
            comment="Nama pengguna unik untuk login.",
        ),
        sa.Column(
            "full_name",
            sa.String(length=120),
            nullable=False,
            comment="Nama lengkap yang tampil pada UI dan struk.",
        ),
        sa.Column(
            "password_hash",
            sa.String(length=255),
            nullable=False,
            comment="Digest PBKDF2 password; teks polos tidak pernah disimpan.",
        ),
        sa.Column(
            "pin_hash",
            sa.String(length=255),
            nullable=False,
            comment="Digest PBKDF2 PIN otorisasi supervisor.",
        ),
        sa.Column(
            "role",
            USER_ROLE_ENUM,
            server_default="OPERATOR",
            nullable=False,
            comment="Peran pengguna: ADMIN, SUPERVISOR, atau OPERATOR.",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
            comment="False menonaktifkan akun tanpa menghapus riwayatnya.",
        ),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("username", name=op.f("uq_users_username")),
    )
    op.create_index(op.f("ix_users_role"), "users", ["role"], unique=False)

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            nullable=True,
            comment="Pelaku aksi; NULL bila akun pelaku telah dihapus.",
        ),
        sa.Column(
            "action",
            sa.String(length=50),
            nullable=False,
            comment="Kode aksi, contoh LOGIN, VOID_TICKET, UPDATE_SETTINGS.",
        ),
        sa.Column(
            "target_table",
            sa.String(length=50),
            nullable=True,
            comment="Nama tabel yang terdampak.",
        ),
        sa.Column(
            "target_id",
            sa.Integer(),
            nullable=True,
            comment="Primary key baris yang terdampak.",
        ),
        sa.Column(
            "details",
            sa.Text(),
            nullable=True,
            comment="Keterangan tambahan dalam bentuk teks bebas.",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="Waktu aksi tercatat (zona waktu server).",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_audit_logs_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(
        op.f("ix_audit_logs_action"), "audit_logs", ["action"], unique=False
    )
    op.create_index(
        op.f("ix_audit_logs_created_at"), "audit_logs", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_audit_logs_user_id"), "audit_logs", ["user_id"], unique=False
    )


def downgrade() -> None:
    """Drop the audit trail, accounts, and scale configuration tables."""
    op.drop_index(op.f("ix_audit_logs_user_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_created_at"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_action"), table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index(op.f("ix_users_role"), table_name="users")
    op.drop_table("users")
    op.drop_table("scale_configs")
