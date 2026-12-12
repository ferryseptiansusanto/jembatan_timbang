"""switch to role based cameras

Finishes the camera redesign (Task 5.5.2) by making ``cameras`` and
``weighing_ticket_photos`` the single source of truth:

* every legacy path still present on ``weighing_tickets`` is copied into
  ``weighing_ticket_photos`` (``cctv_in_path`` -> ``PLATE``/``IN``/``CAMERA``,
  ``cctv_out_path`` -> ``PLATE``/``OUT``/``CAMERA``, ``do_photo_path`` ->
  ``DO``/``IN``/``UPLOAD``),
* the legacy camera URLs of ``scale_configs`` are copied into
  ``cameras.source`` (``cctv_in_url`` -> ``PLATE``, ``cctv_out_url`` ->
  ``LOAD``) so the administrator does not have to retype them,
* only then are the five legacy columns dropped
  (``cctv_in_path``, ``cctv_out_path``, ``do_photo_path``, ``cctv_in_url``,
  ``cctv_out_url``).

The copy is guarded twice: rows are inserted only when the target slot is still
empty (so the revision is idempotent), and every legacy path is verified to
exist in the photo table before its column disappears - any mismatch raises
``RuntimeError`` and PostgreSQL rolls the whole DDL transaction back.
``ScaleConfig.cctv_enabled`` is kept because it stays the master switch of the
camera plugin.

``downgrade()`` recreates the five columns and copies the last stored path per
slot back into them. Photos of other slots stay in ``weighing_ticket_photos``,
so nothing is deleted, but a legacy column can only carry one path per ticket -
that limit is documented in the model history.

Revision ID: c1a2b3d4e5f6
Revises: b7f1c2d3e4a5
Create Date: 2026-12-12 08:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1a2b3d4e5f6"
down_revision: str | Sequence[str] | None = "b7f1c2d3e4a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"

#: ``(legacy_column, role, stage, source)`` tuples copied to the photo table.
LEGACY_PHOTO_SLOTS: tuple[tuple[str, str, str, str], ...] = (
    ("cctv_in_path", "PLATE", "IN", "CAMERA"),
    ("cctv_out_path", "PLATE", "OUT", "CAMERA"),
    ("do_photo_path", "DO", "IN", "UPLOAD"),
)

#: ``(camera_role, legacy_scale_config_column)`` tuples used to migrate URLs.
LEGACY_CAMERA_SOURCES: tuple[tuple[str, str], ...] = (
    ("PLATE", "cctv_in_url"),
    ("LOAD", "cctv_out_url"),
)


def _backfill_legacy_photos() -> None:
    """Copy every legacy path that is not yet stored as a ticket photo."""
    connection = op.get_bind()
    for column, role, stage, source in LEGACY_PHOTO_SLOTS:
        connection.execute(
            sa.text(
                f"""
                INSERT INTO weighing_ticket_photos
                    (ticket_id, camera_id, role, stage, source, path,
                     captured_at)
                SELECT t.id, NULL, CAST(:role AS VARCHAR(10)),
                       CAST(:stage AS VARCHAR(10)), CAST(:source AS VARCHAR(10)),
                       t.{column}, COALESCE(t.time_1, t.created_at)
                FROM weighing_tickets AS t
                WHERE t.{column} IS NOT NULL AND btrim(t.{column}) <> ''
                  AND NOT EXISTS (
                      SELECT 1
                      FROM weighing_ticket_photos AS p
                      WHERE p.ticket_id = t.id
                        AND p.role = :role
                        AND p.stage = :stage
                        AND p.source = :source
                  )
                """
            ),
            {"role": role, "stage": stage, "source": source},
        )


def _assert_photos_backfilled() -> None:
    """Abort the revision when a legacy path was not copied to the photo table."""
    connection = op.get_bind()
    for column, role, stage, source in LEGACY_PHOTO_SLOTS:
        missing = connection.execute(
            sa.text(
                f"""
                SELECT count(*)
                FROM weighing_tickets AS t
                WHERE t.{column} IS NOT NULL AND btrim(t.{column}) <> ''
                  AND NOT EXISTS (
                      SELECT 1
                      FROM weighing_ticket_photos AS p
                      WHERE p.ticket_id = t.id
                        AND p.role = :role
                        AND p.stage = :stage
                        AND p.source = :source
                  )
                """
            ),
            {"role": role, "stage": stage, "source": source},
        ).scalar_one()
        if missing:
            raise RuntimeError(
                f"{missing} tiket masih menyimpan {column} yang belum tersalin "
                "ke weighing_ticket_photos; migrasi dibatalkan."
            )


def _backfill_camera_sources() -> None:
    """Copy the legacy CCTV URLs of ``scale_configs`` into ``cameras.source``."""
    connection = op.get_bind()
    for role, column in LEGACY_CAMERA_SOURCES:
        connection.execute(
            sa.text(
                f"""
                UPDATE cameras
                SET source = (
                    SELECT NULLIF(btrim(s.{column}), '')
                    FROM scale_configs AS s
                    ORDER BY s.id
                    LIMIT 1
                )
                WHERE role = :role
                  AND (source IS NULL OR btrim(source) = '')
                """
            ),
            {"role": role},
        )


def _restore_legacy_from_photos() -> None:
    """Copy the last photo per legacy slot back into the recreated columns."""
    connection = op.get_bind()
    for column, role, stage, source in LEGACY_PHOTO_SLOTS:
        connection.execute(
            sa.text(
                f"""
                UPDATE weighing_tickets AS t
                SET {column} = (
                    SELECT p.path
                    FROM weighing_ticket_photos AS p
                    WHERE p.ticket_id = t.id
                      AND p.role = :role
                      AND p.stage = :stage
                      AND p.source = :source
                    ORDER BY p.captured_at DESC, p.id DESC
                    LIMIT 1
                )
                WHERE EXISTS (
                    SELECT 1
                    FROM weighing_ticket_photos AS p
                    WHERE p.ticket_id = t.id
                      AND p.role = :role
                      AND p.stage = :stage
                      AND p.source = :source
                )
                """
            ),
            {"role": role, "stage": stage, "source": source},
        )


def _restore_legacy_camera_urls() -> None:
    """Copy ``cameras.source`` back into the recreated ``scale_configs`` URLs."""
    connection = op.get_bind()
    for role, column in LEGACY_CAMERA_SOURCES:
        connection.execute(
            sa.text(
                f"""
                UPDATE scale_configs AS s
                SET {column} = (
                    SELECT c.source
                    FROM cameras AS c
                    WHERE c.role = :role
                      AND c.source IS NOT NULL AND btrim(c.source) <> ''
                    LIMIT 1
                )
                WHERE EXISTS (
                    SELECT 1
                    FROM cameras AS c
                    WHERE c.role = :role
                      AND c.source IS NOT NULL AND btrim(c.source) <> ''
                )
                """
            ),
            {"role": role},
        )


def upgrade() -> None:
    """Backfill the role based tables, then drop the five legacy columns."""
    op.execute(LOCK_TIMEOUT)
    if not op.get_context().as_sql:
        _backfill_camera_sources()
        _backfill_legacy_photos()
        _assert_photos_backfilled()

    op.drop_column("weighing_tickets", "do_photo_path")
    op.drop_column("weighing_tickets", "cctv_in_path")
    op.drop_column("weighing_tickets", "cctv_out_path")
    op.drop_column("scale_configs", "cctv_in_url")
    op.drop_column("scale_configs", "cctv_out_url")


def downgrade() -> None:
    """Recreate the legacy columns and copy the last photo per slot back."""
    op.execute(LOCK_TIMEOUT)
    op.add_column(
        "scale_configs",
        sa.Column(
            "cctv_in_url",
            sa.String(length=255),
            nullable=True,
            comment="URL snapshot CCTV arah masuk.",
        ),
    )
    op.add_column(
        "scale_configs",
        sa.Column(
            "cctv_out_url",
            sa.String(length=255),
            nullable=True,
            comment="URL snapshot CCTV arah keluar.",
        ),
    )
    op.add_column(
        "weighing_tickets",
        sa.Column(
            "do_photo_path",
            sa.String(length=255),
            nullable=True,
            comment="Path relatif foto Surat Jalan di dalam BASE_IMAGE_URL.",
        ),
    )
    op.add_column(
        "weighing_tickets",
        sa.Column(
            "cctv_in_path",
            sa.String(length=255),
            nullable=True,
            comment="Path relatif snapshot CCTV Timbang 1 (diisi Task T4.1.1).",
        ),
    )
    op.add_column(
        "weighing_tickets",
        sa.Column(
            "cctv_out_path",
            sa.String(length=255),
            nullable=True,
            comment="Path relatif snapshot CCTV Timbang 2 (diisi Task T4.1.1).",
        ),
    )
    if not op.get_context().as_sql:
        _restore_legacy_camera_urls()
        _restore_legacy_from_photos()



