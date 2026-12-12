"""Headless schema assertions for the Task 0.1.2 SQLAlchemy models.

These tests inspect ``Base.metadata`` only, so they run without a database and
guard the rules in ``.cline/rules/04-sqlalchemy-core.md``: precision columns use
``Numeric`` (never ``float``), timestamps are timezone aware, foreign keys declare
``ondelete``, and no binary blob column exists.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, Text

from models import (
    AuditLog,
    Base,
    ScaleConfig,
    User,
    UserRole,
    WeighingTicket,
)

EXPECTED_TABLES = {
    "users",
    "scale_configs",
    "audit_logs",
    # Task T2.1.1 master data tables (``20-1-app-blueprint.md``)
    "vehicle_types",
    "vehicles",
    "partners",
    "materials",
    # Task T3.2.1 weighing transactions (``20-2-weighbridge-domain.md``)
    "weighing_tickets",
    # Task 5.5.1 role based cameras and the five photos of one ticket
    "cameras",
    "weighing_ticket_photos",
}


def test_barrel_registers_every_table() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_constraint_naming_convention_is_applied() -> None:
    users = Base.metadata.tables["users"]

    assert users.primary_key.name == "pk_users"
    unique_names = {constraint.name for constraint in users.constraints}
    assert "uq_users_username" in unique_names


def test_every_timestamp_column_is_timezone_aware() -> None:
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, DateTime):
                assert column.type.timezone is True, f"{table.name}.{column.name}"


@pytest.mark.parametrize("table_name", ["users", "scale_configs"])
def test_business_tables_have_audit_columns(table_name: str) -> None:
    columns = Base.metadata.tables[table_name].columns

    assert "created_at" in columns
    assert "updated_at" in columns
    assert columns["created_at"].server_default is not None
    assert columns["updated_at"].onupdate is not None


def test_audit_log_has_single_created_at() -> None:
    columns = Base.metadata.tables["audit_logs"].columns

    assert "created_at" in columns
    assert "updated_at" not in columns


def test_weight_and_percentage_columns_are_numeric() -> None:
    columns = Base.metadata.tables["scale_configs"].columns
    precise_columns = [
        column for column in columns if column.name.endswith(("_kg", "_percent"))
    ]

    assert {column.name for column in precise_columns} == {
        "zero_band_kg",
        "stability_tolerance_kg",
        "loadcell_capacity_kg",
        "loadcell_error_percent",
        "min_net_weight_kg",
    }
    for column in precise_columns:
        assert isinstance(column.type, Numeric), column.name
        assert column.type.asdecimal is True


def test_no_binary_blob_column_is_used() -> None:
    for table in Base.metadata.tables.values():
        for column in table.columns:
            assert column.type.__class__.__name__ != "LargeBinary"


def test_scale_config_plugin_defaults_are_disabled() -> None:
    columns = Base.metadata.tables["scale_configs"].columns

    assert columns["base_image_url"].nullable is True
    assert ScaleConfig().base_image_url is None
    for name in ("cctv_enabled", "gate_enabled", "rfid_anpr_enabled"):
        assert isinstance(columns[name].type, Boolean)
        assert str(columns[name].server_default.arg).lower() == "false"


def test_scale_config_image_paths_are_strings() -> None:
    columns = Base.metadata.tables["scale_configs"].columns

    assert isinstance(columns["base_image_url"].type, String)
    assert columns["base_image_url"].type.length == 255

    assert isinstance(columns["rfid_anpr_endpoint"].type, String)


def test_scale_config_no_longer_stores_camera_urls() -> None:
    columns = Base.metadata.tables["scale_configs"].columns

    for name in ("cctv_in_url", "cctv_out_url"):
        assert name not in columns


def test_scale_config_check_constraints_are_named() -> None:
    names = {
        constraint.name
        for constraint in Base.metadata.tables["scale_configs"].constraints
        if constraint.name and constraint.name.startswith("ck_")
    }

    assert names == {
        "ck_scale_configs_baudrate_positive",
        "ck_scale_configs_data_bits_range",
        "ck_scale_configs_flow_control_known",
        "ck_scale_configs_loadcell_capacity_positive",
        "ck_scale_configs_loadcell_count_positive",
        "ck_scale_configs_loadcell_error_percent_non_negative",
        "ck_scale_configs_min_net_weight_non_negative",
        "ck_scale_configs_parity_known",
        "ck_scale_configs_stability_tolerance_non_negative",
        "ck_scale_configs_stop_bits_known",
    }


def test_scale_config_defaults_to_8n1_without_flow_control() -> None:
    columns = Base.metadata.tables["scale_configs"].columns

    assert columns["data_bits"].default.arg == 8
    assert isinstance(columns["data_bits"].type, Integer)
    assert columns["parity"].default.arg == "N"
    assert isinstance(columns["parity"].type, String)
    assert columns["parity"].type.length == 1
    assert columns["stop_bits"].default.arg == "1"
    assert columns["stop_bits"].type.length == 3
    assert columns["flow_control"].default.arg == "NONE"
    assert columns["flow_control"].type.length == 10
    for name in ("data_bits", "parity", "stop_bits", "flow_control"):
        assert columns[name].nullable is False


def test_scale_config_defaults_match_the_blueprint() -> None:
    columns = Base.metadata.tables["scale_configs"].columns

    assert columns["com_port"].default.arg == "COM1"
    assert columns["baudrate"].default.arg == 9600
    assert columns["loadcell_count"].default.arg == 4
    assert columns["loadcell_capacity_kg"].default.arg == Decimal("50000.00")
    assert columns["loadcell_error_percent"].default.arg == Decimal("0.1000")
    assert columns["min_net_weight_kg"].default.arg == Decimal("50.00")


def test_scale_config_instance_starts_without_plugin_configuration() -> None:
    config = ScaleConfig()

    assert config.base_image_url is None
    assert config.gate_endpoint_url is None
    assert config.rfid_anpr_endpoint is None


def test_audit_log_foreign_key_cascades_to_null() -> None:
    foreign_key = next(iter(Base.metadata.tables["audit_logs"].foreign_keys))

    assert foreign_key.column.table.name == "users"
    assert foreign_key.ondelete == "SET NULL"
    assert foreign_key.constraint.name == "fk_audit_logs_user_id_users"


def test_audit_log_search_columns_are_indexed() -> None:
    indexed = {index.name for index in Base.metadata.tables["audit_logs"].indexes}

    assert indexed == {
        "ix_audit_logs_user_id",
        "ix_audit_logs_action",
        "ix_audit_logs_created_at",
    }


def test_user_username_is_unique_and_role_is_indexed() -> None:
    users = Base.metadata.tables["users"]

    assert users.columns["username"].unique is True
    assert "ix_users_role" in {index.name for index in users.indexes}


def test_audit_log_details_are_free_text() -> None:
    details = Base.metadata.tables["audit_logs"].columns["details"]

    assert isinstance(details.type, Text)


def test_user_helpers_hash_credentials(fast_hashing: int) -> None:
    user = User(username="operator1", full_name="Operator Satu")

    user.set_password("Rahasia#2026")
    user.set_pin("123456")

    assert "Rahasia#2026" not in user.password_hash
    assert user.verify_password("Rahasia#2026") is True
    assert user.verify_password("salah") is False
    assert user.verify_pin("123456") is True
    assert user.verify_pin("654321") is False


@pytest.mark.parametrize(
    ("role", "is_admin", "is_supervisor", "is_operator", "can_override"),
    [
        (UserRole.ADMIN, True, False, False, True),
        (UserRole.SUPERVISOR, False, True, False, True),
        (UserRole.OPERATOR, False, False, True, False),
    ],
)
def test_user_role_helpers(
    role: UserRole,
    is_admin: bool,
    is_supervisor: bool,
    is_operator: bool,
    can_override: bool,
) -> None:
    user = User(role=role)

    assert user.is_admin is is_admin
    assert user.is_supervisor is is_supervisor
    assert user.is_operator is is_operator
    assert user.can_authorise_override is can_override


def test_user_and_audit_log_repr_are_readable() -> None:
    user = User(id=7, username="admin", role=UserRole.ADMIN)
    entry = AuditLog(id=3, action="LOGIN", target_table="users", target_id=7)

    assert "username='admin'" in repr(user)
    assert "action='LOGIN'" in repr(entry)


# ---------------------------------------------------------------------------
# Task 5.5.1 - role based cameras and per ticket photos
# ---------------------------------------------------------------------------
def test_camera_role_and_code_are_unique() -> None:
    cameras = Base.metadata.tables["cameras"]

    assert cameras.columns["role"].unique is True
    assert cameras.columns["code"].unique is True


def test_camera_source_is_an_optional_short_string() -> None:
    source = Base.metadata.tables["cameras"].columns["source"]

    assert isinstance(source.type, String)
    assert source.type.length == 255
    assert source.nullable is True
    assert source.default is None


def test_camera_capture_parameters_use_the_blueprint_defaults() -> None:
    columns = Base.metadata.tables["cameras"].columns

    assert columns["capture_width"].default.arg == 1280
    assert columns["capture_height"].default.arg == 720
    assert columns["jpeg_quality"].default.arg == 85
    assert columns["rotate_deg"].default.arg == 0
    assert columns["sort_order"].default.arg == 0
    assert isinstance(columns["timeout_s"].type, Numeric)
    assert columns["timeout_s"].default.arg == Decimal("5.00")
    assert columns["trigger_stage"].default.arg == "BOTH"
    assert columns["is_enabled"].default.arg is False
    assert columns["show_preview"].default.arg is True
    for name in ("flip_horizontal", "flip_vertical"):
        assert isinstance(columns[name].type, Boolean)
        assert columns[name].default.arg is False


def test_camera_check_constraints_are_named() -> None:
    names = {
        constraint.name
        for constraint in Base.metadata.tables["cameras"].constraints
        if constraint.name and constraint.name.startswith("ck_")
    }

    assert names == {
        "ck_cameras_camera_role",
        "ck_cameras_camera_trigger",
        "ck_cameras_capture_height_range",
        "ck_cameras_capture_width_range",
        "ck_cameras_jpeg_quality_range",
        "ck_cameras_rotate_known",
        "ck_cameras_timeout_positive",
    }


def test_camera_enums_are_stored_as_varchar() -> None:
    columns = Base.metadata.tables["cameras"].columns

    assert columns["role"].type.enums == ["PLATE", "LOAD", "DO"]
    assert columns["role"].type.native_enum is False
    assert columns["trigger_stage"].type.enums == ["IN", "OUT", "BOTH"]
    assert columns["trigger_stage"].type.native_enum is False


def test_ticket_photo_slot_is_unique_per_role_stage_and_source() -> None:
    constraints = [
        constraint
        for constraint in Base.metadata.tables[
            "weighing_ticket_photos"
        ].constraints
        if constraint.name == "uq_weighing_ticket_photos_photo_slot"
    ]

    assert len(constraints) == 1
    assert [column.name for column in constraints[0].columns] == [
        "ticket_id",
        "role",
        "stage",
        "source",
    ]


def test_ticket_photo_foreign_keys_declare_ondelete() -> None:
    table = Base.metadata.tables["weighing_ticket_photos"]
    foreign_keys = {key.parent.name: key for key in table.foreign_keys}

    assert foreign_keys["ticket_id"].column.table.name == "weighing_tickets"
    assert foreign_keys["ticket_id"].ondelete == "CASCADE"
    assert foreign_keys["camera_id"].column.table.name == "cameras"
    assert foreign_keys["camera_id"].ondelete == "SET NULL"
    assert table.columns["camera_id"].nullable is True
    assert table.columns["ticket_id"].nullable is False


def test_ticket_photo_stores_a_relative_path_without_blob() -> None:
    columns = Base.metadata.tables["weighing_ticket_photos"].columns

    assert isinstance(columns["path"].type, String)
    assert columns["path"].type.length == 255
    assert columns["path"].nullable is False
    assert columns["captured_at"].type.timezone is True
    assert columns["source"].type.enums == ["CAMERA", "UPLOAD"]
    assert columns["stage"].type.enums == ["IN", "OUT"]


def test_ticket_relationship_deletes_its_photos_with_it() -> None:
    photos = WeighingTicket.photos.property

    assert photos.cascade.delete_orphan is True
    assert photos.passive_deletes is True
    assert photos.mapper.class_.__tablename__ == "weighing_ticket_photos"
