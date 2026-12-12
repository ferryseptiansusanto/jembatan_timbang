"""Integration tests for the standard Alembic workflow (Task 0.1.1 / 0.1.2).

The first real revision (``ac8d5408c828``) is created by Task 0.1.2, so these
tests now verify that ``upgrade head`` builds the three core tables and that
``downgrade base`` removes them symmetrically.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from core.database import (
    EXPECTED_SCHEMA_REVISION,
    read_schema_revision,
    verify_schema_revision,
)
from core.exceptions import MigrationError
from models.base import Base

pytestmark = pytest.mark.integration

CORE_TABLES = {"users", "scale_configs", "audit_logs"}
CAMERA_TABLES = {"cameras", "weighing_ticket_photos"}
# Revision that introduced the UART framing columns; downgrading to it must
# remove those columns again regardless of how many revisions follow it.
SERIAL_FRAME_BASE_REVISION = "c3d4e5f6a7b8"
# Revision before the role based cameras existed; downgrading to it must remove
# ``cameras`` and ``weighing_ticket_photos`` again.
CAMERA_BASE_REVISION = "2882001395bf"
# Revision that created the camera tables but still kept the legacy columns;
# it is the parent of the destructive "switch to role based cameras" revision.
LEGACY_PHOTO_BASE_REVISION = "b7f1c2d3e4a5"
LEGACY_TICKET_COLUMNS = {"do_photo_path", "cctv_in_path", "cctv_out_path"}
LEGACY_CONFIG_COLUMNS = {"cctv_in_url", "cctv_out_url"}
FRAME_COLUMNS = {"data_bits", "parity", "stop_bits", "flow_control"}
FRAME_CHECKS = {
    "ck_scale_configs_data_bits_range",
    "ck_scale_configs_flow_control_known",
    "ck_scale_configs_parity_known",
    "ck_scale_configs_stop_bits_known",
}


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


def test_head_revision_adds_the_serial_frame_columns(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    columns = {
        column["name"] for column in inspect(db_engine).get_columns("scale_configs")
    }

    assert FRAME_COLUMNS <= columns
    nullable = {
        column["name"]: column["nullable"]
        for column in inspect(db_engine).get_columns("scale_configs")
    }
    for name in FRAME_COLUMNS:
        assert nullable[name] is False


def test_downgrade_one_revision_removes_the_serial_frame_columns(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, SERIAL_FRAME_BASE_REVISION)

    columns = {
        column["name"] for column in inspect(db_engine).get_columns("scale_configs")
    }

    assert FRAME_COLUMNS.isdisjoint(columns)
    assert "com_port" in columns
    assert "baudrate" in columns


def test_frame_check_constraints_use_the_model_names(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    names = {
        constraint["name"]
        for constraint in inspect(db_engine).get_check_constraints("scale_configs")
    }

    assert FRAME_CHECKS <= names


def test_frame_check_constraints_reject_out_of_range_values(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    check = text(
        "INSERT INTO scale_configs (com_port, baudrate, data_bits, parity, "
        "stop_bits, flow_control) VALUES ('COM9', 9600, :data_bits, :parity, "
        ":stop_bits, :flow_control)"
    )

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(
                check,
                {
                    "data_bits": 7,
                    "parity": "E",
                    "stop_bits": "3",
                    "flow_control": "NONE",
                },
            )


def test_head_revision_creates_the_camera_tables(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    tables = set(inspect(db_engine).get_table_names())

    assert CAMERA_TABLES <= tables


def test_downgrade_one_revision_removes_the_camera_tables(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, CAMERA_BASE_REVISION)

    tables = set(inspect(db_engine).get_table_names())

    assert CAMERA_TABLES.isdisjoint(tables)
    assert "weighing_tickets" in tables


def test_camera_columns_keep_the_model_defaults(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    columns = {
        column["name"]: column for column in inspect(db_engine).get_columns("cameras")
    }

    assert set(columns) == {
        "id",
        "code",
        "name",
        "role",
        "source",
        "trigger_stage",
        "is_enabled",
        "show_preview",
        "capture_width",
        "capture_height",
        "jpeg_quality",
        "rotate_deg",
        "flip_horizontal",
        "flip_vertical",
        "timeout_s",
        "sort_order",
        "created_at",
        "updated_at",
    }
    assert columns["source"]["nullable"] is True
    assert columns["role"]["nullable"] is False
    assert columns["role"]["type"].__class__.__name__ != "ENUM"
    assert columns["role"]["type"].length == 10


def test_camera_check_constraints_match_the_model(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    names = {
        constraint["name"]
        for constraint in inspect(db_engine).get_check_constraints("cameras")
    }

    assert {
        "ck_cameras_camera_role",
        "ck_cameras_camera_trigger",
        "ck_cameras_capture_height_range",
        "ck_cameras_capture_width_range",
        "ck_cameras_jpeg_quality_range",
        "ck_cameras_rotate_known",
        "ck_cameras_timeout_positive",
    } <= names


def test_upgrade_backfills_the_legacy_image_paths(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, CAMERA_BASE_REVISION)
    try:
        with db_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO weighing_tickets (ticket_no, plate_number, "
                    "do_photo_path, cctv_in_path, cctv_out_path, time_1, time_2) "
                    "VALUES ('WB-20261211-9001', 'L9001AB', :do_path, :in_path, "
                    ":out_path, now(), now())"
                ),
                {
                    "do_path": "2026/12/WB-20261211-9001_sj.jpg",
                    "in_path": "2026/12/WB-20261211-9001_in.jpg",
                    "out_path": "2026/12/WB-20261211-9001_out.jpg",
                },
            )

        command.upgrade(alembic_config, "head")

        with db_engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT role, stage, source, path "
                    "FROM weighing_ticket_photos "
                    "WHERE ticket_id = (SELECT id FROM weighing_tickets "
                    "WHERE ticket_no = 'WB-20261211-9001') "
                    "ORDER BY role, stage"
                )
            ).all()
    finally:
        _delete_legacy_ticket(db_engine, "WB-20261211-9001")

    assert [tuple(row) for row in rows] == [
        ("DO", "IN", "UPLOAD", "2026/12/WB-20261211-9001_sj.jpg"),
        ("PLATE", "IN", "CAMERA", "2026/12/WB-20261211-9001_in.jpg"),
        ("PLATE", "OUT", "CAMERA", "2026/12/WB-20261211-9001_out.jpg"),
    ]


def _delete_legacy_ticket(db_engine: Engine, ticket_no: str) -> None:
    """Remove the fixture row inserted by the backfill test."""
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM weighing_ticket_photos WHERE ticket_id IN "
                "(SELECT id FROM weighing_tickets WHERE ticket_no = :ticket_no)"
            ),
            {"ticket_no": ticket_no},
        )
        connection.execute(
            text("DELETE FROM weighing_tickets WHERE ticket_no = :ticket_no"),
            {"ticket_no": ticket_no},
        )


def _column_names(db_engine: Engine, table: str) -> set[str]:
    """Return the column names of ``table`` in the test database."""
    return {column["name"] for column in inspect(db_engine).get_columns(table)}


def _insert_photo_ticket(db_engine: Engine, ticket_no: str) -> int:
    """Insert one ticket plus its three legacy-equivalent photos."""
    folder = f"2026/12/{ticket_no}"
    with db_engine.begin() as connection:
        ticket_id = connection.execute(
            text(
                "INSERT INTO weighing_tickets "
                "(ticket_no, plate_number, time_1, time_2) "
                "VALUES (:ticket_no, 'L9101AB', now(), now()) RETURNING id"
            ),
            {"ticket_no": ticket_no},
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO weighing_ticket_photos "
                "(ticket_id, role, stage, source, path, captured_at) "
                "VALUES (:ticket_id, :role, :stage, :source, :path, now())"
            ),
            [
                {
                    "ticket_id": ticket_id,
                    "role": "DO",
                    "stage": "IN",
                    "source": "UPLOAD",
                    "path": f"{folder}_sj.jpg",
                },
                {
                    "ticket_id": ticket_id,
                    "role": "PLATE",
                    "stage": "IN",
                    "source": "CAMERA",
                    "path": f"{folder}_in.jpg",
                },
                {
                    "ticket_id": ticket_id,
                    "role": "PLATE",
                    "stage": "OUT",
                    "source": "CAMERA",
                    "path": f"{folder}_out.jpg",
                },
            ],
        )
    return ticket_id


def test_head_revision_drops_the_legacy_columns(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    ticket_columns = _column_names(db_engine, "weighing_tickets")
    config_columns = _column_names(db_engine, "scale_configs")

    assert LEGACY_TICKET_COLUMNS.isdisjoint(ticket_columns)
    assert LEGACY_CONFIG_COLUMNS.isdisjoint(config_columns)
    assert "cctv_enabled" in config_columns
    assert "plate_number" in ticket_columns


def test_downgrade_restores_the_legacy_columns(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, LEGACY_PHOTO_BASE_REVISION)

    assert LEGACY_TICKET_COLUMNS <= _column_names(db_engine, "weighing_tickets")
    assert LEGACY_CONFIG_COLUMNS <= _column_names(db_engine, "scale_configs")


def test_upgrade_copies_paths_written_after_the_previous_revision(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, LEGACY_PHOTO_BASE_REVISION)
    try:
        with db_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO weighing_tickets "
                    "(ticket_no, plate_number, cctv_in_path, time_1) "
                    "VALUES ('WB-20261212-9201', 'L9201AB', :in_path, now())"
                ),
                {"in_path": "2026/12/WB-20261212-9201_in.jpg"},
            )

        command.upgrade(alembic_config, "head")

        with db_engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT role, stage, source, path "
                    "FROM weighing_ticket_photos "
                    "WHERE ticket_id = (SELECT id FROM weighing_tickets "
                    "WHERE ticket_no = 'WB-20261212-9201')"
                )
            ).all()
    finally:
        _delete_legacy_ticket(db_engine, "WB-20261212-9201")

    assert [tuple(row) for row in rows] == [
        ("PLATE", "IN", "CAMERA", "2026/12/WB-20261212-9201_in.jpg"),
    ]


def test_upgrade_backfills_the_camera_sources(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, LEGACY_PHOTO_BASE_REVISION)
    try:
        with db_engine.begin() as connection:
            connection.execute(text("DELETE FROM cameras"))
            connection.execute(
                text(
                    "INSERT INTO cameras "
                    "(code, name, role, trigger_stage, is_enabled) VALUES "
                    "('CAM-PLAT', 'Kamera Plat', 'PLATE', 'IN', true), "
                    "('CAM-MUATAN', 'Kamera Muatan', 'LOAD', 'BOTH', true)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO scale_configs "
                    "(com_port, baudrate, cctv_in_url, cctv_out_url) "
                    "SELECT 'COM19', 9600, 'webcam:0', 'rtsp://load/stream' "
                    "WHERE NOT EXISTS (SELECT 1 FROM scale_configs)"
                )
            )
            connection.execute(
                text(
                    "UPDATE scale_configs SET cctv_in_url = 'webcam:0', "
                    "cctv_out_url = 'rtsp://load/stream'"
                )
            )

        command.upgrade(alembic_config, "head")

        with db_engine.connect() as connection:
            rows = connection.execute(
                text("SELECT role, source FROM cameras ORDER BY role")
            ).all()
    finally:
        with db_engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM cameras "
                    "WHERE code IN ('CAM-PLAT', 'CAM-MUATAN')"
                )
            )
            connection.execute(
                text("DELETE FROM scale_configs WHERE com_port = 'COM19'")
            )

    assert [(str(row[0]), row[1]) for row in rows] == [
        ("LOAD", "rtsp://load/stream"),
        ("PLATE", "webcam:0"),
    ]


def test_downgrade_restores_the_legacy_paths_from_the_photo_table(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    _insert_photo_ticket(db_engine, "WB-20261212-9301")
    try:
        command.downgrade(alembic_config, LEGACY_PHOTO_BASE_REVISION)

        with db_engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT do_photo_path, cctv_in_path, cctv_out_path "
                    "FROM weighing_tickets "
                    "WHERE ticket_no = 'WB-20261212-9301'"
                )
            ).one()
    finally:
        _delete_legacy_ticket(db_engine, "WB-20261212-9301")

    assert tuple(row) == (
        "2026/12/WB-20261212-9301_sj.jpg",
        "2026/12/WB-20261212-9301_in.jpg",
        "2026/12/WB-20261212-9301_out.jpg",
    )


def _include_object(
    object_: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Skip Alembic's own bookkeeping table during the drift check."""
    return not (type_ == "table" and name == "alembic_version")


def test_migrations_match_the_models(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    with db_engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"include_object": _include_object}
        )
        differences = compare_metadata(context, Base.metadata)

    assert differences == []

def test_expected_revision_constant_matches_the_alembic_head(
    alembic_config: Config,
) -> None:
    script = ScriptDirectory.from_config(alembic_config)

    assert script.get_heads() == [EXPECTED_SCHEMA_REVISION]


def test_schema_guard_accepts_a_database_at_head(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")

    assert read_schema_revision(db_engine) == EXPECTED_SCHEMA_REVISION
    assert verify_schema_revision(db_engine) == EXPECTED_SCHEMA_REVISION


def test_schema_guard_rejects_a_database_behind_head(
    alembic_config: Config, db_engine: Engine
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "-1")

    with pytest.raises(MigrationError) as exc_info:
        verify_schema_revision(db_engine)

    assert EXPECTED_SCHEMA_REVISION in str(exc_info.value)



