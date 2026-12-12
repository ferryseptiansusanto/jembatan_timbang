"""create cameras and ticket photos

Replaces the fixed ``cctv_in_url``/``cctv_out_url`` pair with three functional
cameras (Task 5.5.1, ``20-1``/``20-3``):

* ``cameras`` - one row per role (``PLATE``, ``LOAD``, ``DO``) holding the source
  (``webcam:0``, ``rtsp://...``, or an HTTP snapshot URL), the weighing stage that
  triggers the snapshot, the capture size, the JPEG quality, the rotation/flip
  transform, and the per camera timeout,
* ``weighing_ticket_photos`` - one row per captured photo, keyed by
  ``(ticket_id, role, stage, source)``. The plate and load cameras fire at both
  weighing stages and the Surat Jalan document at the start of the weighing, so a
  ticket owns five photos instead of the two legacy path columns.

Both enums are rendered as ``VARCHAR`` + ``CHECK`` (``native_enum=False``), so
``downgrade()`` only drops the tables instead of a PostgreSQL ``ENUM`` type.

``upgrade()`` also backfills the three legacy path columns
(``do_photo_path`` -> ``DO``/``IN``/``UPLOAD``, ``cctv_in_path`` ->
``PLATE``/``IN``/``CAMERA``, ``cctv_out_path`` -> ``PLATE``/``OUT``/``CAMERA``).
The legacy columns stay in place on purpose: Task 5.5.5 drops them once every
module reads ``weighing_ticket_photos``, and keeping them here means the
intermediate revisions never lose historical data.

Revision ID: b7f1c2d3e4a5
Revises: 2882001395bf
Create Date: 2026-12-11 08:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7f1c2d3e4a5"
down_revision: str | Sequence[str] | None = "2882001395bf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CAMERA_ROLE_ENUM = sa.Enum(
    "PLATE",
    "LOAD",
    "DO",
    name="camera_role",
    native_enum=False,
    create_constraint=True,
    length=10,
)
CAMERA_TRIGGER_ENUM = sa.Enum(
    "IN",
    "OUT",
    "BOTH",
    name="camera_trigger",
    native_enum=False,
    create_constraint=True,
    length=10,
)
PHOTO_ROLE_ENUM = sa.Enum(
    "PLATE",
    "LOAD",
    "DO",
    name="photo_role",
    native_enum=False,
    create_constraint=True,
    length=10,
)
PHOTO_STAGE_ENUM = sa.Enum(
    "IN",
    "OUT",
    name="photo_stage",
    native_enum=False,
    create_constraint=True,
    length=10,
)
PHOTO_SOURCE_ENUM = sa.Enum(
    "CAMERA",
    "UPLOAD",
    name="photo_source",
    native_enum=False,
    create_constraint=True,
    length=10,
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



def upgrade() -> None:
    """Create both tables, their indexes, and backfill the legacy paths."""
    op.create_table(
        "cameras",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "code",
            sa.String(length=20),
            nullable=False,
            comment="Kode unik kamera, contoh CAM-PLAT.",
        ),
        sa.Column(
            "name",
            sa.String(length=120),
            nullable=False,
            comment="Nama kamera yang tampil pada layar Settings.",
        ),
        sa.Column(
            "role",
            CAMERA_ROLE_ENUM,
            nullable=False,
            comment="Peran fungsional kamera; satu kamera untuk setiap peran.",
        ),
        sa.Column(
            "source",
            sa.String(length=255),
            nullable=True,
            comment=(
                "Sumber gambar: webcam:0, rtsp://..., atau URL snapshot HTTP; "
                "NULL bila belum dikonfigurasi."
            ),
        ),
        sa.Column(
            "trigger_stage",
            CAMERA_TRIGGER_ENUM,
            server_default="BOTH",
            nullable=False,
            comment="Tahap penimbangan yang memicu potret otomatis.",
        ),
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="True bila kamera dipakai pada layar penimbangan.",
        ),
        sa.Column(
            "show_preview",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
            comment="True bila pratinjau langsung ditampilkan di layar timbang.",
        ),
        sa.Column(
            "capture_width",
            sa.Integer(),
            server_default=sa.text("1280"),
            nullable=False,
            comment="Lebar gambar tersimpan (piksel); 0 berarti resolusi asli.",
        ),
        sa.Column(
            "capture_height",
            sa.Integer(),
            server_default=sa.text("720"),
            nullable=False,
            comment="Tinggi gambar tersimpan (piksel); 0 berarti resolusi asli.",
        ),
        sa.Column(
            "jpeg_quality",
            sa.Integer(),
            server_default=sa.text("85"),
            nullable=False,
            comment="Kualitas JPEG hasil potret (60-95).",
        ),
        sa.Column(
            "rotate_deg",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
            comment=(
                "Rotasi gambar searah jarum jam: 0, 90, 180, atau 270 derajat."
            ),
        ),
        sa.Column(
            "flip_horizontal",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="True bila gambar dicerminkan secara horizontal.",
        ),
        sa.Column(
            "flip_vertical",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="True bila gambar dicerminkan secara vertikal.",
        ),
        sa.Column(
            "timeout_s",
            sa.Numeric(precision=5, scale=2),
            server_default=sa.text("5.00"),
            nullable=False,
            comment="Batas waktu satu kali potret (detik).",
        ),
        sa.Column(
            "sort_order",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
            comment="Urutan tampil kamera pada layar penimbangan.",
        ),
        *_audit_columns(),
        sa.CheckConstraint(
            "capture_width BETWEEN 0 AND 4096",
            name=op.f("ck_cameras_capture_width_range"),
        ),
        sa.CheckConstraint(
            "capture_height BETWEEN 0 AND 4096",
            name=op.f("ck_cameras_capture_height_range"),
        ),
        sa.CheckConstraint(
            "jpeg_quality BETWEEN 60 AND 95",
            name=op.f("ck_cameras_jpeg_quality_range"),
        ),
        sa.CheckConstraint(
            "rotate_deg IN (0, 90, 180, 270)",
            name=op.f("ck_cameras_rotate_known"),
        ),
        sa.CheckConstraint("timeout_s > 0", name=op.f("ck_cameras_timeout_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cameras")),
        sa.UniqueConstraint("code", name=op.f("uq_cameras_code")),
        sa.UniqueConstraint("role", name=op.f("uq_cameras_role")),
    )
    op.create_table(
        "weighing_ticket_photos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            nullable=False,
            comment="Tiket pemilik foto; dihapus bersama tiketnya.",
        ),
        sa.Column(
            "camera_id",
            sa.Integer(),
            nullable=True,
            comment="Kamera asal foto; NULL untuk unggahan operator.",
        ),
        sa.Column(
            "role",
            PHOTO_ROLE_ENUM,
            nullable=False,
            comment="Peran foto: PLATE, LOAD, atau DO.",
        ),
        sa.Column(
            "stage",
            PHOTO_STAGE_ENUM,
            nullable=False,
            comment="Tahap potret: IN (Timbang 1) atau OUT (Timbang 2).",
        ),
        sa.Column(
            "source",
            PHOTO_SOURCE_ENUM,
            nullable=False,
            comment="Sumber foto: CAMERA atau UPLOAD.",
        ),
        sa.Column(
            "path",
            sa.String(length=255),
            nullable=False,
            comment="Path relatif berkas foto di dalam BASE_IMAGE_URL.",
        ),
        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="Waktu foto diambil (zona waktu server).",
        ),
        *_audit_columns(),
        sa.ForeignKeyConstraint(
            ["camera_id"],
            ["cameras.id"],
            name=op.f("fk_weighing_ticket_photos_camera_id_cameras"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["ticket_id"],
            ["weighing_tickets.id"],
            name=op.f("fk_weighing_ticket_photos_ticket_id_weighing_tickets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_weighing_ticket_photos")),
        sa.UniqueConstraint(
            "ticket_id",
            "role",
            "stage",
            "source",
            name=op.f("uq_weighing_ticket_photos_photo_slot"),
        ),
    )
    op.create_index(
        op.f("ix_weighing_ticket_photos_camera_id"),
        "weighing_ticket_photos",
        ["camera_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weighing_ticket_photos_ticket_id"),
        "weighing_ticket_photos",
        ["ticket_id"],
        unique=False,
    )
    _backfill_legacy_photos()


def _backfill_legacy_photos() -> None:
    """Copy the three legacy path columns into ``weighing_ticket_photos``.

    Old tickets keep their evidence: the document photo becomes a ``DO`` photo of
    ``UPLOAD`` source, while the two CCTV snapshots become the ``PLATE`` photos of
    Timbang 1 and Timbang 2. ``camera_id`` stays ``NULL`` because the legacy
    configuration only stored URLs, never camera rows.
    """
    op.execute(
        sa.text(
            """
            INSERT INTO weighing_ticket_photos
                (ticket_id, camera_id, role, stage, source, path, captured_at)
            SELECT t.id, NULL, 'PLATE', 'IN', 'CAMERA', t.cctv_in_path,
                   COALESCE(t.time_1, t.created_at)
            FROM weighing_tickets AS t
            WHERE t.cctv_in_path IS NOT NULL AND t.cctv_in_path <> ''
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO weighing_ticket_photos
                (ticket_id, camera_id, role, stage, source, path, captured_at)
            SELECT t.id, NULL, 'PLATE', 'OUT', 'CAMERA', t.cctv_out_path,
                   COALESCE(t.time_2, t.created_at)
            FROM weighing_tickets AS t
            WHERE t.cctv_out_path IS NOT NULL AND t.cctv_out_path <> ''
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO weighing_ticket_photos
                (ticket_id, camera_id, role, stage, source, path, captured_at)
            SELECT t.id, NULL, 'DO', 'IN', 'UPLOAD', t.do_photo_path,
                   COALESCE(t.time_1, t.created_at)
            FROM weighing_tickets AS t
            WHERE t.do_photo_path IS NOT NULL AND t.do_photo_path <> ''
            """
        )
    )


def downgrade() -> None:
    """Drop the photo and camera tables again.

    The legacy path columns were never removed by ``upgrade()``, so no historical
    image reference is lost when this revision is reverted.
    """
    op.drop_index(
        op.f("ix_weighing_ticket_photos_ticket_id"),
        table_name="weighing_ticket_photos",
    )
    op.drop_index(
        op.f("ix_weighing_ticket_photos_camera_id"),
        table_name="weighing_ticket_photos",
    )
    op.drop_table("weighing_ticket_photos")
    op.drop_table("cameras")