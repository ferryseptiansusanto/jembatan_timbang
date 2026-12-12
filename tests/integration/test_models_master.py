"""Integration tests for the ``scale_configs`` table (Task 0.1.2).

Verifies default values, ``Decimal`` precision (no float drift), nullable image
paths, plugin enable flags, and the ``CHECK`` constraints that reject physically
impossible calibration values.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import ScaleConfig

pytestmark = pytest.mark.integration


def _add_config(db_session: Session, **overrides: object) -> ScaleConfig:
    config = ScaleConfig(**overrides)
    db_session.add(config)
    return config


def test_defaults_are_stored_by_the_database(db_session: Session) -> None:
    _add_config(db_session)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(ScaleConfig)).one()

    assert stored.com_port == "COM1"
    assert stored.baudrate == 9600
    assert stored.data_bits == 8
    assert stored.parity == "N"
    assert stored.stop_bits == "1"
    assert stored.flow_control == "NONE"
    assert stored.zero_band_kg == Decimal("0.00")
    assert stored.stability_tolerance_kg == Decimal("10.00")
    assert stored.loadcell_count == 4
    assert stored.loadcell_capacity_kg == Decimal("50000.00")
    assert stored.loadcell_error_percent == Decimal("0.1000")
    assert stored.min_net_weight_kg == Decimal("50.00")
    assert stored.base_image_url is None
    assert stored.cctv_enabled is False
    assert stored.gate_enabled is False
    assert stored.rfid_anpr_enabled is False
    assert stored.created_at.tzinfo is not None


def test_calibration_values_preserve_decimal_precision(db_session: Session) -> None:
    _add_config(
        db_session,
        loadcell_count=8,
        loadcell_capacity_kg=Decimal("30000.00"),
        loadcell_error_percent=Decimal("0.0250"),
        stability_tolerance_kg=Decimal("5.50"),
    )
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(ScaleConfig)).one()

    assert stored.loadcell_count == 8
    assert stored.loadcell_capacity_kg == Decimal("30000.00")
    assert stored.loadcell_error_percent == Decimal("0.0250")
    assert stored.stability_tolerance_kg == Decimal("5.50")
    assert isinstance(stored.loadcell_error_percent, Decimal)


def test_values_are_rounded_to_the_column_scale(db_session: Session) -> None:
    _add_config(db_session, min_net_weight_kg=Decimal("50.129"))
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(ScaleConfig.min_net_weight_kg)).one()

    assert stored == Decimal("50.13")


def test_image_urls_and_plugin_endpoints_are_optional(db_session: Session) -> None:
    _add_config(db_session)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(ScaleConfig)).one()

    assert stored.gate_endpoint_url is None
    assert stored.rfid_anpr_endpoint is None


def test_plugin_configuration_can_be_enabled(db_session: Session) -> None:
    _add_config(
        db_session,
        base_image_url="D:/timbang/images",
        cctv_enabled=True,
        gate_enabled=True,
        gate_endpoint_url="http://gate.local/open",
        rfid_anpr_enabled=True,
        rfid_anpr_endpoint="http://anpr.local/read",
    )
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(ScaleConfig)).one()

    assert stored.base_image_url == "D:/timbang/images"
    assert stored.cctv_enabled is True
    assert stored.gate_enabled is True
    assert stored.gate_endpoint_url == "http://gate.local/open"
    assert stored.rfid_anpr_enabled is True
    assert stored.rfid_anpr_endpoint == "http://anpr.local/read"


def test_legacy_7e1_frame_can_be_stored(db_session: Session) -> None:
    _add_config(
        db_session,
        com_port="COM4",
        baudrate=9600,
        data_bits=7,
        parity="E",
        stop_bits="1",
        flow_control="RTSCTS",
    )
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(ScaleConfig)).one()

    assert stored.data_bits == 7
    assert stored.parity == "E"
    assert stored.stop_bits == "1"
    assert stored.flow_control == "RTSCTS"


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"baudrate": 0}, "ck_scale_configs_baudrate_positive"),
        ({"data_bits": 4}, "ck_scale_configs_data_bits_range"),
        ({"data_bits": 9}, "ck_scale_configs_data_bits_range"),
        ({"parity": "X"}, "ck_scale_configs_parity_known"),
        ({"stop_bits": "3"}, "ck_scale_configs_stop_bits_known"),
        ({"flow_control": "HARDWARE"}, "ck_scale_configs_flow_control_known"),
        ({"loadcell_count": 0}, "ck_scale_configs_loadcell_count_positive"),
        (
            {"loadcell_capacity_kg": Decimal("0.00")},
            "ck_scale_configs_loadcell_capacity_positive",
        ),
        (
            {"loadcell_error_percent": Decimal("-0.0100")},
            "ck_scale_configs_loadcell_error_percent_non_negative",
        ),
        (
            {"stability_tolerance_kg": Decimal("-1.00")},
            "ck_scale_configs_stability_tolerance_non_negative",
        ),
        (
            {"min_net_weight_kg": Decimal("-5.00")},
            "ck_scale_configs_min_net_weight_non_negative",
        ),
    ],
)
def test_invalid_calibration_values_are_rejected(
    db_session: Session, overrides: dict[str, object], constraint: str
) -> None:
    _add_config(db_session, **overrides)

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert constraint in str(excinfo.value)
    db_session.rollback()


def test_repr_shows_serial_settings(db_session: Session) -> None:
    config = _add_config(db_session, com_port="COM7", baudrate=19200)
    db_session.flush()

    assert "com_port='COM7'" in repr(config)
    assert "baudrate=19200" in repr(config)
