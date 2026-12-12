"""Unit tests for ``hardware.serial_reader`` (Task 1.1.1).

Covers the happy path (industrial indicator frames are parsed into
``Decimal`` kilograms and the simulator produces stable readings), the edge cases
(read timeout, corrupt frame, zero band, tonnes/grams, tolerance band stability),
and the negative cases (unplugged cable, unopenable port, invalid configuration),
all without opening a real COM port (``.cline/rules/20-3-weighbridge-hardware.md``).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.config import Settings
from hardware import serial_reader
from hardware.serial_reader import (
    MODE_SERIAL,
    MODE_SIMULATOR,
    ScaleReader,
    ScaleReaderConfig,
    ScaleReading,
    SimulatorSource,
    StabilityDetector,
    parse_indicator_line,
)
from tests.fakes import FakeSerialFactory, FakeSerialPort

# ---------------------------------------------------------------------------
# Frame parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("frame", "expected_weight", "expected_stable"),
    [
        ("ST,GS,+0014520kg", Decimal("14520.00"), True),
        (b"\x02ST,GS,+0014520kg\r\n", Decimal("14520.00"), True),
        ("US,NT,-0000010 kg", Decimal("-10.00"), False),
        ("  14520.5 KG\r\n", Decimal("14520.50"), None),
        ("ST,GS,0.00kg", Decimal("0.00"), True),
    ],
)
def test_parse_indicator_line_reads_kilogram_frames(
    frame: str | bytes,
    expected_weight: Decimal,
    expected_stable: bool | None,
) -> None:
    sample = parse_indicator_line(frame)

    assert sample is not None
    assert sample.weight_kg == expected_weight
    assert isinstance(sample.weight_kg, Decimal)
    assert sample.is_stable is expected_stable
    assert sample.unit == "kg"


def test_parse_indicator_line_converts_tonnes() -> None:
    sample = parse_indicator_line("US,NT,+1,5t")

    assert sample is not None
    assert sample.weight_kg == Decimal("1500.00")


def test_parse_indicator_line_converts_grams() -> None:
    sample = parse_indicator_line("ST,GS,1500g")

    assert sample is not None
    assert sample.weight_kg == Decimal("1.50")


@pytest.mark.parametrize(
    "frame",
    [None, "", "   ", "\r\n", "ST,GS,----", "abc", "ST,GS"],
)
def test_parse_indicator_line_returns_none_for_corrupt_frames(
    frame: str | None,
) -> None:
    assert parse_indicator_line(frame) is None


def test_parse_indicator_line_quantises_half_cent_kilograms() -> None:
    sample = parse_indicator_line("ST,GS,14520.005kg")

    assert sample is not None
    assert sample.weight_kg == Decimal("14520.01")


# ---------------------------------------------------------------------------
# Stability detector
# ---------------------------------------------------------------------------


def test_stability_detector_needs_consecutive_samples() -> None:
    detector = StabilityDetector(tolerance_kg=Decimal("5.00"), required_samples=3)

    assert detector.feed(Decimal("100.00")) is False
    assert detector.feed(Decimal("102.00")) is False
    assert detector.feed(Decimal("101.00")) is True
    assert detector.streak == 3


def test_stability_detector_resets_outside_the_tolerance_band() -> None:
    detector = StabilityDetector(tolerance_kg=Decimal("1.00"), required_samples=2)

    detector.feed(Decimal("100.00"))

    assert detector.feed(Decimal("500.00")) is False
    assert detector.streak == 1
    assert detector.is_stable is False


def test_stability_detector_reset_forgets_every_sample() -> None:
    detector = StabilityDetector(tolerance_kg=Decimal("1.00"), required_samples=1)
    detector.feed(Decimal("100.00"))

    detector.reset()

    assert detector.streak == 0
    assert detector.is_stable is False


@pytest.mark.parametrize(
    ("tolerance", "samples"),
    [
        (Decimal("-1.00"), 3),
        (Decimal("1.00"), 0),
    ],
)
def test_stability_detector_rejects_invalid_parameters(
    tolerance: Decimal,
    samples: int,
) -> None:
    with pytest.raises(ValueError):
        StabilityDetector(tolerance_kg=tolerance, required_samples=samples)


# ---------------------------------------------------------------------------
# Simulator source
# ---------------------------------------------------------------------------


def test_simulator_source_is_deterministic() -> None:
    first = SimulatorSource(
        base_weight_kg=Decimal("10000.00"),
        noise_kg=Decimal("5.00"),
        seed=42,
    )
    second = SimulatorSource(
        base_weight_kg=Decimal("10000.00"),
        noise_kg=Decimal("5.00"),
        seed=42,
    )

    assert [first.next_weight() for _ in range(5)] == [
        second.next_weight() for _ in range(5)
    ]


def test_simulator_source_without_noise_keeps_the_base_weight() -> None:
    source = SimulatorSource(base_weight_kg=Decimal("14520.00"), seed=7)

    assert {source.next_weight() for _ in range(5)} == {Decimal("14520.00")}


def test_simulator_source_rejects_negative_noise() -> None:
    with pytest.raises(ValueError):
        SimulatorSource(noise_kg=Decimal("-1.00"))


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def test_config_defaults_to_simulator_without_a_com_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for variable in ("SCALE_COM_PORT", "SCALE_BAUDRATE", "SCALE_SIMULATOR"):
        monkeypatch.delenv(variable, raising=False)

    config = ScaleReaderConfig.from_settings(Settings(_env_file=None))

    assert config.mode == MODE_SIMULATOR
    assert config.is_simulator is True
    assert config.serial_label == "simulator"


def test_config_defaults_to_8n1_without_flow_control() -> None:
    config = ScaleReaderConfig()

    assert config.data_bits == 8
    assert config.parity == "N"
    assert config.stop_bits == "1"
    assert config.flow_control == "NONE"
    assert config.frame_label == "8-N-1"


def test_config_reads_the_env_frame_parameters() -> None:
    settings = Settings(
        _env_file=None,
        scale_com_port="COM5",
        scale_data_bits=7,
        scale_parity="e",
        scale_stop_bits="2",
        scale_flow_control="rtscts",
    )

    config = ScaleReaderConfig.from_settings(settings)

    assert config.frame_label == "7-E-2"
    assert config.flow_control == "RTSCTS"


def test_config_uses_serial_when_a_com_port_is_configured() -> None:
    settings = Settings(_env_file=None, scale_com_port=" COM5 ", scale_baudrate=4800)

    config = ScaleReaderConfig.from_settings(settings)

    assert config.mode == MODE_SERIAL
    assert config.com_port == "COM5"
    assert config.baudrate == 4800
    assert config.serial_label == "COM5@4800"


def test_config_simulator_flag_overrides_the_com_port() -> None:
    settings = Settings(_env_file=None, scale_com_port="COM5", scale_simulator=True)

    assert ScaleReaderConfig.from_settings(settings).mode == MODE_SIMULATOR


def test_from_scale_config_prefers_the_stored_com_port() -> None:
    stored = SimpleNamespace(com_port=" COM7 ", baudrate=19200)
    settings = Settings(
        _env_file=None, scale_com_port="COM5", scale_baudrate=4800
    )

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.mode == MODE_SERIAL
    assert config.com_port == "COM7"
    assert config.baudrate == 19200
    assert config.serial_label == "COM7@19200"


def test_from_scale_config_falls_back_to_env_when_the_row_is_empty() -> None:
    stored = SimpleNamespace(com_port="", baudrate=0)
    settings = Settings(
        _env_file=None, scale_com_port="COM5", scale_baudrate=4800
    )

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.com_port == "COM5"
    assert config.baudrate == 4800
    assert config.mode == MODE_SERIAL


def test_from_scale_config_without_a_row_starts_the_simulator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for variable in ("SCALE_COM_PORT", "SCALE_BAUDRATE", "SCALE_SIMULATOR"):
        monkeypatch.delenv(variable, raising=False)

    config = ScaleReaderConfig.from_scale_config(None, Settings(_env_file=None))

    assert config.mode == MODE_SIMULATOR
    assert config.com_port == ""


def test_from_scale_config_keeps_the_env_simulator_flag() -> None:
    stored = SimpleNamespace(com_port="COM7", baudrate=19200)
    settings = Settings(_env_file=None, scale_simulator=True)

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.mode == MODE_SIMULATOR
    assert config.com_port == "COM7"


def test_from_scale_config_ignores_an_unusable_baudrate() -> None:
    stored = SimpleNamespace(com_port="COM7", baudrate="salah")
    settings = Settings(_env_file=None, scale_baudrate=4800)

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.baudrate == 4800
    assert config.mode == MODE_SERIAL


def test_from_scale_config_treats_empty_columns_as_missing() -> None:
    stored = SimpleNamespace(com_port=None, baudrate=None)
    settings = Settings(
        _env_file=None, scale_com_port="COM5", scale_baudrate=4800
    )

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.com_port == "COM5"
    assert config.baudrate == 4800


def test_from_scale_config_prefers_the_stored_frame_parameters() -> None:
    stored = SimpleNamespace(
        com_port="COM7",
        baudrate=19200,
        data_bits=7,
        parity="E",
        stop_bits="1",
        flow_control="NONE",
    )
    settings = Settings(
        _env_file=None,
        scale_com_port="COM5",
        scale_baudrate=4800,
    )

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.frame_label == "7-E-1"
    assert config.flow_control == "NONE"


def test_from_scale_config_falls_back_to_the_env_frame() -> None:
    stored = SimpleNamespace(
        com_port="",
        baudrate=0,
        data_bits=0,
        parity="",
        stop_bits="",
        flow_control="",
    )
    settings = Settings(
        _env_file=None,
        scale_com_port="COM5",
        scale_baudrate=4800,
        scale_data_bits=7,
        scale_parity="E",
    )

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.frame_label == "7-E-1"
    assert config.mode == MODE_SERIAL


def test_from_scale_config_sanitises_an_unknown_frame() -> None:
    """A bad row must never block the start-up; it degrades to 8-N-1."""
    stored = SimpleNamespace(
        com_port="COM7",
        baudrate=19200,
        data_bits=9,
        parity="X",
        stop_bits="3",
        flow_control="HARDWARE",
    )

    config = ScaleReaderConfig.from_scale_config(stored, Settings(_env_file=None))

    assert config.frame_label == "8-N-1"
    assert config.flow_control == "NONE"
    assert config.mode == MODE_SERIAL


def test_from_scale_config_replaces_1_5_stop_bits_without_five_data_bits() -> None:
    stored = SimpleNamespace(
        com_port="COM7",
        baudrate=19200,
        data_bits=7,
        parity="N",
        stop_bits="1.5",
        flow_control="NONE",
    )

    config = ScaleReaderConfig.from_scale_config(stored, Settings(_env_file=None))

    assert config.data_bits == 7
    assert config.stop_bits == "1"


@pytest.mark.parametrize(
    ("stored_value", "env_value", "expected"),
    [("tujuh", 0, 8), ("tujuh", 7, 7), (0, 7, 7)],
)
def test_from_scale_config_treats_unusable_data_bits_as_missing(
    stored_value: object,
    env_value: int,
    expected: int,
) -> None:
    stored = SimpleNamespace(
        com_port="COM7",
        baudrate=19200,
        data_bits=stored_value,
    )
    settings = Settings(_env_file=None, scale_data_bits=env_value)

    config = ScaleReaderConfig.from_scale_config(stored, settings)

    assert config.data_bits == expected


@pytest.mark.parametrize(
    "overrides",
    [
        {"mode": "ETHERNET"},
        {"mode": MODE_SERIAL, "com_port": "  "},
        {"baudrate": 0},
        {"data_bits": 4},
        {"data_bits": 9},
        {"parity": "X"},
        {"stop_bits": "3"},
        {"stop_bits": "1.5", "data_bits": 7},
        {"flow_control": "HARDWARE"},
        {"read_timeout_s": 0},
        {"poll_interval_s": 0},
        {"reconnect_interval_s": -1},
        {"stability_tolerance_kg": Decimal("-0.01")},
        {"stability_samples": 0},
        {"zero_band_kg": Decimal("-1")},
        {"simulator_noise_kg": Decimal("-1")},
    ],
)
def test_config_rejects_invalid_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ScaleReaderConfig(**overrides)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# ScaleReader — simulator mode
# ---------------------------------------------------------------------------


def test_simulator_reader_reports_a_stable_weight(
    simulator_reader: ScaleReader,
) -> None:
    reading = simulator_reader.read_once()

    assert reading.weight_kg == Decimal("14520.00")
    assert reading.is_stable is True
    assert reading.is_connected is True
    assert simulator_reader.is_simulator is True
    assert simulator_reader.mode == MODE_SIMULATOR


def test_simulator_reader_open_and_close_are_safe() -> None:
    reader = ScaleReader(ScaleReaderConfig(mode=MODE_SIMULATOR))

    assert reader.open() is True
    reader.close()
    reader.close()

    assert reader.is_connected is False


def test_simulator_reader_weight_fluctuates_as_moving() -> None:
    reader = ScaleReader(
        ScaleReaderConfig(
            mode=MODE_SIMULATOR,
            simulator_weight_kg=Decimal("10000.00"),
            simulator_noise_kg=Decimal("50.00"),
            simulator_seed=11,
            stability_samples=2,
            stability_tolerance_kg=Decimal("1.00"),
        )
    )

    readings = [reader.read_once() for _ in range(6)]

    assert all(isinstance(reading.weight_kg, Decimal) for reading in readings)
    assert any(reading.is_moving for reading in readings)


# ---------------------------------------------------------------------------
# ScaleReader — RS232 mode (fake serial port)
# ---------------------------------------------------------------------------


def _serial_reader(
    factory: FakeSerialFactory,
    *,
    clock: object | None = None,
    **overrides: object,
) -> ScaleReader:
    """Build a serial mode reader bound to ``factory``."""
    values: dict[str, object] = {
        "mode": MODE_SERIAL,
        "com_port": "COM3",
        "baudrate": 19200,
        "reconnect_interval_s": 2.0,
        "stability_samples": 1,
    }
    values.update(overrides)
    config = ScaleReaderConfig(**values)  # type: ignore[arg-type]
    kwargs: dict[str, object] = {"serial_factory": factory}
    if clock is not None:
        kwargs["clock"] = clock
    return ScaleReader(config, **kwargs)  # type: ignore[arg-type]


def test_serial_reader_opens_the_port_with_the_configured_parameters() -> None:
    factory = FakeSerialFactory(["ST,GS,+0000500kg"])
    reader = _serial_reader(factory)

    reading = reader.read_once()

    assert reading.weight_kg == Decimal("500.00")
    assert reading.is_connected is True
    assert reader.is_connected is True
    assert factory.open_calls == [
        {
            "port": "COM3",
            "baudrate": 19200,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 1,
            "xonxoff": False,
            "rtscts": False,
            "dsrdtr": False,
            "timeout": serial_reader.DEFAULT_READ_TIMEOUT_S,
            "write_timeout": serial_reader.DEFAULT_READ_TIMEOUT_S,
        }
    ]
    assert factory.last_port is not None
    assert factory.last_port.reset_calls == 1


def test_serial_reader_opens_the_port_with_a_7e1_frame() -> None:
    """Legacy indicators need 7 data bits and even parity (7-E-1)."""
    factory = FakeSerialFactory(["ST,GS,+0000500kg"])
    reader = _serial_reader(
        factory,
        data_bits=7,
        parity="E",
        flow_control="RTSCTS",
    )

    reading = reader.read_once()

    assert reading.weight_kg == Decimal("500.00")
    opened = factory.open_calls[0]
    assert opened["bytesize"] == 7
    assert opened["parity"] == "E"
    assert opened["stopbits"] == 1
    assert opened["rtscts"] is True
    assert opened["xonxoff"] is False
    assert opened["dsrdtr"] is False


def test_serial_reader_maps_1_5_stop_bits_to_pyserial() -> None:
    factory = FakeSerialFactory(["ST,GS,+0000500kg"])
    reader = _serial_reader(factory, data_bits=5, stop_bits="1.5")

    reader.read_once()

    opened = factory.open_calls[0]
    assert opened["bytesize"] == 5
    assert opened["stopbits"] == 1.5


def test_serial_reader_maps_xonxoff_and_dsrdtr() -> None:
    factory = FakeSerialFactory(["ST,GS,+0000500kg"])
    reader = _serial_reader(factory, flow_control="XONXOFF")

    reader.read_once()

    assert factory.open_calls[0]["xonxoff"] is True
    assert factory.open_calls[0]["rtscts"] is False


def test_serial_reader_parses_consecutive_frames(
    fake_serial_factory: FakeSerialFactory,
) -> None:
    fake_serial_factory._frames = ["ST,GS,+0010000kg", "US,NT,+0010200kg"]
    reader = _serial_reader(fake_serial_factory)

    first = reader.read_once()
    second = reader.read_once()

    assert first.weight_kg == Decimal("10000.00")
    assert first.is_stable is True
    assert second.weight_kg == Decimal("10200.00")
    assert second.is_stable is False


def test_serial_reader_keeps_the_last_weight_on_read_timeout() -> None:
    factory = FakeSerialFactory(["ST,GS,+0010000kg", b""])
    reader = _serial_reader(factory)

    reader.read_once()
    timeout_reading = reader.read_once()

    assert timeout_reading.weight_kg == Decimal("10000.00")
    assert timeout_reading.is_connected is True
    assert timeout_reading.is_stable is False


def test_serial_reader_reports_no_data_before_the_first_frame() -> None:
    reader = _serial_reader(FakeSerialFactory([b""]))

    reading = reader.read_once()

    assert reading.weight_kg is None
    assert reading.is_valid is False
    assert reading.is_connected is True


def test_serial_reader_ignores_a_corrupt_frame() -> None:
    reader = _serial_reader(FakeSerialFactory(["ST,GS,----"]))

    reading = reader.read_once()

    assert reading.is_valid is False
    assert reading.is_connected is True
    assert reading.raw_text == "ST,GS,----"


# ---------------------------------------------------------------------------
# ScaleReader — resilience (DISCONNECTED, reconnect, close)
# ---------------------------------------------------------------------------


class FakeClock:
    """Monotonic clock double so reconnection windows are deterministic."""

    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value


class FailingCloseFactory(FakeSerialFactory):
    """Factory whose ports raise ``OSError`` when they are closed."""

    def __call__(self, **kwargs: object) -> FakeSerialPort:
        port = super().__call__(**kwargs)
        port.close_error = OSError("driver gagal menutup port")
        return port


def test_serial_reader_reports_disconnected_when_the_port_cannot_open() -> None:
    factory = FakeSerialFactory(open_error=OSError("COM3 tidak tersedia"))
    reader = _serial_reader(factory, clock=FakeClock())

    reading = reader.read_once()

    assert reading.is_connected is False
    assert reading.weight_kg is None
    assert reading.is_valid is False
    assert reader.is_connected is False
    assert len(factory.open_calls) == 1


def test_serial_reader_waits_before_retrying_an_unopenable_port() -> None:
    clock = FakeClock()
    factory = FakeSerialFactory(open_error=OSError("COM3 tidak tersedia"))
    reader = _serial_reader(factory, clock=clock)

    reader.read_once()
    reader.read_once()

    assert len(factory.open_calls) == 1

    clock.value = 2.0
    reader.read_once()

    assert len(factory.open_calls) == 2


def test_serial_reader_recovers_after_the_cable_is_reconnected() -> None:
    clock = FakeClock()
    factory = FakeSerialFactory(open_error=OSError("COM3 tidak tersedia"))
    reader = _serial_reader(factory, clock=clock)
    assert reader.read_once().is_connected is False

    factory.open_error = None
    factory._frames = ["ST,GS,+0012345kg"]
    clock.value = 5.0
    reading = reader.read_once()

    assert reading.is_connected is True
    assert reading.weight_kg == Decimal("12345.00")


def test_serial_reader_reports_disconnected_when_the_cable_is_unplugged() -> None:
    factory = FakeSerialFactory([OSError("kabel putus")])
    reader = _serial_reader(factory, clock=FakeClock())

    reading = reader.read_once()

    assert reading.is_connected is False
    assert reader.is_connected is False
    assert factory.last_port is not None
    assert factory.last_port.closed is True


def test_zero_band_snaps_small_weights_to_zero() -> None:
    reader = _serial_reader(
        FakeSerialFactory(["ST,GS,+3kg"]),
        zero_band_kg=Decimal("5.00"),
    )

    assert reader.read_once().weight_kg == Decimal("0.00")


def test_reader_close_releases_the_serial_port() -> None:
    factory = FakeSerialFactory(["ST,GS,+0000100kg"])
    reader = _serial_reader(factory)
    reader.read_once()

    reader.close()
    reader.close()

    assert factory.last_port is not None
    assert factory.last_port.closed is True
    assert reader.is_connected is False


def test_reader_survives_a_failing_port_close() -> None:
    reader = _serial_reader(FailingCloseFactory(["ST,GS,+0000100kg"]))
    reader.read_once()

    reader.close()

    assert reader.is_connected is False


def test_reader_context_manager_opens_and_closes_the_port() -> None:
    factory = FakeSerialFactory(["ST,GS,+0000100kg"])

    with _serial_reader(factory) as reader:
        assert reader.read_once().weight_kg == Decimal("100.00")

    assert factory.last_port is not None
    assert factory.last_port.closed is True


def test_reading_helpers_describe_the_state() -> None:
    valid = ScaleReading(
        weight_kg=Decimal("100.00"),
        is_stable=True,
        is_connected=True,
    )
    moving = ScaleReading(
        weight_kg=Decimal("100.00"),
        is_stable=False,
        is_connected=True,
    )

    assert valid.is_valid is True
    assert valid.is_moving is False
    assert moving.is_moving is True
    assert ScaleReading.disconnected().is_valid is False
    assert ScaleReading.no_data().is_connected is True


def test_serial_reader_falls_back_to_the_stability_detector() -> None:
    """Frames without ST/US tokens rely on the tolerance band detector."""
    reader = _serial_reader(
        FakeSerialFactory(["15000.00 kg", "15000.50 kg"]),
        stability_samples=2,
        stability_tolerance_kg=Decimal("1.00"),
    )

    first = reader.read_once()
    second = reader.read_once()

    assert first.is_stable is False
    assert second.is_stable is True
    assert second.weight_kg == Decimal("15000.50")


def test_reader_exposes_the_polling_intervals() -> None:
    reader = _serial_reader(
        FakeSerialFactory(),
        poll_interval_s=0.05,
        reconnect_interval_s=3.0,
    )

    assert reader.poll_interval_s == 0.05
    assert reader.reconnect_interval_s == 3.0


def test_module_imports_neither_flet_nor_sqlalchemy() -> None:
    source = Path(serial_reader.__file__).read_text(encoding="utf-8")


    assert "import flet" not in source
    assert "import sqlalchemy" not in source
    assert "from flet" not in source
    assert "from sqlalchemy" not in source




