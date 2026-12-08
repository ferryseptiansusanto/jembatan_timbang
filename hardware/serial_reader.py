"""Asynchronous friendly RS232 indicator reader with a simulator mode.

Implements the indikator timbangan reader required by
``.cline/rules/20-3-weighbridge-hardware.md``:

* :class:`ScaleReader` talks to a real weight indicator through ``pyserial``
  (RS232) **and** supports a deterministic **Simulator** mode so development and
  the test suite never need physical hardware,
* :func:`parse_indicator_line` understands the common industrial output formats
  (``ST,GS,+0014520kg`` stable gross, ``US,NT,-0000010 kg`` unstable net, ...),
* :class:`StabilityDetector` keeps a reading stable only while the weight stays
  inside ``stability_tolerance_kg`` for ``stability_samples`` samples, so
  indicators that never emit the ``ST``/``US`` token still work,
* every failure (unplugged cable, ``serial.SerialException``, read timeout,
  corrupt frame, missing library) is converted into a :class:`ScaleReading`
  instead of an exception: the port is closed, the reading reports
  ``is_connected=False`` and the next :meth:`ScaleReader.read_once` retries the
  connection once ``reconnect_interval_s`` has elapsed.

``read_once`` is blocking by design. ``core.app_coordinator.AppCoordinator``
runs it inside ``asyncio.to_thread(...)`` from a ``page.run_task`` background
task, so the Flet single thread never freezes and the port can be closed cleanly
when the window closes (``.cline/rules/03-flet-ui.md``).

This module imports neither ``flet`` nor ``sqlalchemy`` so the Logic/State layers
stay testable headless (``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

import logging
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Final

from core.config import Settings, get_settings
from core.exceptions import ScaleConnectionError

try:  # pragma: no cover - pyserial is a declared dependency (uv add pyserial)
    import serial
except ImportError:  # pragma: no cover - simulator must still work
    serial = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_BAUDRATE",
    "DEFAULT_POLL_INTERVAL_S",
    "DEFAULT_RECONNECT_INTERVAL_S",
    "DEFAULT_STABILITY_SAMPLES",
    "DEFAULT_STABILITY_TOLERANCE_KG",
    "MODE_SERIAL",
    "MODE_SIMULATOR",
    "IndikatorSample",
    "ScaleReader",
    "ScaleReaderConfig",
    "ScaleReading",
    "SimulatorSource",
    "StabilityDetector",
    "parse_indicator_line",
]

MODE_SERIAL: Final = "SERIAL"
MODE_SIMULATOR: Final = "SIMULATOR"

STABLE_TOKEN: Final = "ST"
UNSTABLE_TOKEN: Final = "US"

WEIGHT_QUANTUM: Final = Decimal("0.01")
DEFAULT_BAUDRATE: Final = 9600
DEFAULT_READ_TIMEOUT_S: Final = 0.5
DEFAULT_POLL_INTERVAL_S: Final = 0.2
DEFAULT_RECONNECT_INTERVAL_S: Final = 2.0
DEFAULT_STABILITY_TOLERANCE_KG: Final = Decimal("10.00")
DEFAULT_STABILITY_SAMPLES: Final = 3

UNIT_FACTORS: Final[dict[str, Decimal]] = {
    "kg": Decimal("1"),
    "g": Decimal("0.001"),
    "t": Decimal("1000"),
}

_CONTROL_CHARACTERS: Final = "\x02\x03\x04\x05\r\n\x00"

_WEIGHT_PATTERN: Final = re.compile(
    r"(?P<number>[+-]?\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g|t)?",
    re.IGNORECASE,
)

_STABILITY_PATTERN: Final = re.compile(
    r"(?<![A-Za-z])(?P<token>ST|US)(?![A-Za-z])",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ScaleReading:
    """One reading of the weighbridge indicator.

    ``weight_kg`` is ``None`` when the frame carried no usable number (corrupt
    data, timeout, disconnected cable); callers must then keep the previous
    weight instead of displaying ``0``. Weight is always a ``Decimal`` so no
    business value is ever computed with ``float``.
    """

    weight_kg: Decimal | None
    is_stable: bool
    is_connected: bool
    raw_text: str = ""

    @property
    def is_valid(self) -> bool:
        """``True`` when the frame contained a parsable weight."""
        return self.weight_kg is not None

    @property
    def is_moving(self) -> bool:
        """``True`` for a connected but still moving (``US``) indicator."""
        return self.is_connected and self.weight_kg is not None and not self.is_stable

    @classmethod
    def disconnected(cls, raw_text: str = "") -> ScaleReading:
        """A reading representing a lost serial connection."""
        return cls(
            weight_kg=None,
            is_stable=False,
            is_connected=False,
            raw_text=raw_text,
        )

    @classmethod
    def no_data(cls, raw_text: str = "") -> ScaleReading:
        """A connected reading without a usable weight (timeout / corrupt)."""
        return cls(
            weight_kg=None,
            is_stable=False,
            is_connected=True,
            raw_text=raw_text,
        )


@dataclass(frozen=True, slots=True)
class IndikatorSample:
    """Result of parsing one indicator frame.

    ``is_stable`` is ``None`` when the frame carried no ``ST``/``US`` token, so
    :class:`ScaleReader` can fall back to :class:`StabilityDetector`.
    """

    weight_kg: Decimal
    is_stable: bool | None
    unit: str = "kg"
    raw_text: str = ""


def parse_indicator_line(raw_frame: str | bytes | None) -> IndikatorSample | None:
    """Parse one raw indicator frame into an :class:`IndikatorSample`.

    Supported examples::

        ST,GS,+0014520kg      -> 14520.00 kg, stable
        US,NT,-0000010 kg     -> -10.00 kg, moving
        "  14520.5 KG\\r\\n"    -> 14520.50 kg, stability unknown
        "+1,5t"               -> 1500.00 kg, stability unknown

    ``None`` is returned for empty or corrupt frames (``""``, ``"ST,GS,----"``,
    ``"abc"``); the caller decides whether to keep the previous weight.
    """
    text = _normalise_frame(raw_frame)
    if not text:
        return None
    match = _WEIGHT_PATTERN.search(text)
    if match is None:
        return None
    literal = match.group("number").replace(",", ".")
    try:
        weight = Decimal(literal)
    except (InvalidOperation, ValueError):  # pragma: no cover - defensive guard
        return None
    unit = (match.group("unit") or "kg").lower()
    factor = UNIT_FACTORS[unit]
    weight = (weight * factor).quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP)
    return IndikatorSample(
        weight_kg=weight,
        is_stable=_stability_token(text),
        unit=unit,
        raw_text=text,
    )


def _normalise_frame(raw_frame: str | bytes | None) -> str:
    """Decode and trim STX/ETX, CR/LF, and surrounding blanks from a frame."""
    if raw_frame is None:
        return ""
    if isinstance(raw_frame, (bytes, bytearray)):
        text = bytes(raw_frame).decode("ascii", errors="replace")
    else:
        text = str(raw_frame)
    return text.strip(_CONTROL_CHARACTERS).strip()


def _stability_token(text: str) -> bool | None:
    """Return the stability announced by the frame, or ``None`` when absent."""
    tokens = {
        match.group("token").upper()
        for match in _STABILITY_PATTERN.finditer(text)
    }
    if STABLE_TOKEN in tokens:
        return True
    if UNSTABLE_TOKEN in tokens:
        return False
    return None


@dataclass(slots=True)
class StabilityDetector:
    """Detect stability from consecutive weights inside a tolerance band.

    Used when the indicator does not emit the ``ST``/``US`` token: a reading is
    stable once ``required_samples`` consecutive weights stay within
    ``tolerance_kg`` of each other. ``Decimal`` arithmetic keeps the comparison
    exact (``.cline/rules/04-sqlalchemy-core.md``).
    """

    tolerance_kg: Decimal = DEFAULT_STABILITY_TOLERANCE_KG
    required_samples: int = DEFAULT_STABILITY_SAMPLES
    _last_weight: Decimal | None = field(default=None, init=False, repr=False)
    _streak: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self.tolerance_kg = Decimal(str(self.tolerance_kg))
        if self.tolerance_kg < 0:
            raise ValueError("Toleransi kestabilan tidak boleh negatif.")
        if self.required_samples < 1:
            raise ValueError("Jumlah sampel kestabilan minimal 1.")

    @property
    def streak(self) -> int:
        """Number of consecutive samples inside the tolerance band."""
        return self._streak

    @property
    def is_stable(self) -> bool:
        """``True`` when the current streak already reaches the requirement."""
        return self._streak >= self.required_samples

    def feed(self, weight_kg: Decimal) -> bool:
        """Register one weight sample and return the resulting stability."""
        weight = Decimal(weight_kg)
        last = self._last_weight
        if last is None or abs(weight - last) > self.tolerance_kg:
            self._streak = 1
        else:
            self._streak += 1
        self._last_weight = weight
        return self.is_stable

    def reset(self) -> None:
        """Forget every sample (connection lost, port reopened, ...)."""
        self._last_weight = None
        self._streak = 0


@dataclass(slots=True)
class SimulatorSource:
    """Deterministic weight generator used by :data:`MODE_SIMULATOR`.

    ``noise_kg`` adds a reproducible fluctuation (seeded ``random``) so the
    stability detector can be exercised without a physical platform.
    """

    base_weight_kg: Decimal = Decimal("14520.00")
    noise_kg: Decimal = Decimal("0.00")
    seed: int | None = None
    _random: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.base_weight_kg = Decimal(str(self.base_weight_kg)).quantize(
            WEIGHT_QUANTUM
        )
        self.noise_kg = Decimal(str(self.noise_kg))
        if self.noise_kg < 0:
            raise ValueError("Simulasi fluktuasi tidak boleh negatif.")
        self._random = random.Random(self.seed)

    def next_weight(self) -> Decimal:
        """Return the next simulated weight in kilograms."""
        noise = Decimal("0.00")
        if self.noise_kg > 0:
            span = float(self.noise_kg)
            noise = Decimal(str(round(self._random.uniform(-span, span), 2)))
        return (self.base_weight_kg + noise).quantize(WEIGHT_QUANTUM)


@dataclass(frozen=True, slots=True)
class ScaleReaderConfig:
    """Immutable configuration of one :class:`ScaleReader`.

    Values mirror the ``ScaleConfig`` table (``models/master.py``) and the
    ``SCALE_*`` keys of the ``.env`` file. Every invalid combination raises a
    ``ValueError`` with an Indonesian message, so the Settings screen can surface
    it directly (``.cline/rules/01-python-style.md``).
    """

    mode: str = MODE_SIMULATOR
    com_port: str = ""
    baudrate: int = DEFAULT_BAUDRATE
    read_timeout_s: float = DEFAULT_READ_TIMEOUT_S
    stability_tolerance_kg: Decimal = DEFAULT_STABILITY_TOLERANCE_KG
    stability_samples: int = DEFAULT_STABILITY_SAMPLES
    zero_band_kg: Decimal = Decimal("0.00")
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S
    reconnect_interval_s: float = DEFAULT_RECONNECT_INTERVAL_S
    simulator_weight_kg: Decimal = Decimal("14520.00")
    simulator_noise_kg: Decimal = Decimal("0.00")
    simulator_seed: int | None = None

    def __post_init__(self) -> None:
        """Normalise the mode and validate every numeric parameter."""
        mode = (self.mode or "").strip().upper()
        if mode not in (MODE_SERIAL, MODE_SIMULATOR):
            raise ValueError(
                f"Mode pembaca timbangan tidak dikenal: {self.mode!r}."
            )
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "com_port", (self.com_port or "").strip())
        object.__setattr__(
            self,
            "stability_tolerance_kg",
            Decimal(str(self.stability_tolerance_kg)),
        )
        object.__setattr__(self, "zero_band_kg", Decimal(str(self.zero_band_kg)))
        object.__setattr__(
            self,
            "simulator_weight_kg",
            Decimal(str(self.simulator_weight_kg)),
        )
        object.__setattr__(
            self,
            "simulator_noise_kg",
            Decimal(str(self.simulator_noise_kg)),
        )
        if self.baudrate <= 0:
            raise ValueError("Baudrate harus lebih besar dari nol.")
        if self.read_timeout_s <= 0:
            raise ValueError("Timeout pembacaan serial harus lebih besar dari nol.")
        if self.poll_interval_s <= 0:
            raise ValueError("Interval polling timbangan harus lebih besar dari nol.")
        if self.reconnect_interval_s < 0:
            raise ValueError("Interval koneksi ulang tidak boleh negatif.")
        if self.stability_tolerance_kg < 0:
            raise ValueError("Toleransi kestabilan tidak boleh negatif.")
        if self.stability_samples < 1:
            raise ValueError("Jumlah sampel kestabilan minimal 1.")
        if self.zero_band_kg < 0:
            raise ValueError("Ambang nol tidak boleh negatif.")
        if self.simulator_noise_kg < 0:
            raise ValueError("Simulasi fluktuasi tidak boleh negatif.")
        if self.mode == MODE_SERIAL and not self.com_port:
            raise ValueError("Port COM wajib diisi pada mode serial.")

    @property
    def is_simulator(self) -> bool:
        """``True`` when the reader generates weights instead of reading RS232."""
        return self.mode == MODE_SIMULATOR

    @property
    def serial_label(self) -> str:
        """Human readable connection label used in log messages."""
        if self.is_simulator:
            return "simulator"
        return f"{self.com_port}@{self.baudrate}"

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> ScaleReaderConfig:
        """Build a config from the ``SCALE_*`` environment variables.

        The database driven ``ScaleConfig`` (Task 1.2.1) overrides this bootstrap
        configuration later; without a ``SCALE_COM_PORT`` the reader starts in
        Simulator mode so the application runs on a developer PC.
        """
        resolved = settings if settings is not None else get_settings()
        com_port = (resolved.scale_com_port or "").strip()
        mode = (
            MODE_SIMULATOR
            if resolved.scale_simulator or not com_port
            else MODE_SERIAL
        )
        return cls(
            mode=mode,
            com_port=com_port,
            baudrate=resolved.scale_baudrate,
        )


class ScaleReader:
    """Read the weighbridge indicator through RS232 or the built-in simulator.

    ``read_once`` and ``close`` are **blocking**: ``AppCoordinator`` calls
    ``read_once`` from ``asyncio.to_thread(...)`` and ``close`` from the window
    close handler, so the Flet UI thread never waits on the serial port.

    Failures never propagate: a broken cable returns
    ``ScaleReading(is_connected=False)``, the port is closed, and the next call
    reconnects once ``config.reconnect_interval_s`` has elapsed.
    """

    def __init__(
        self,
        config: ScaleReaderConfig | None = None,
        *,
        serial_factory: Callable[..., Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config or ScaleReaderConfig()
        self._serial_factory = serial_factory
        self._clock = clock
        self._stream: Any | None = None
        self._connected = False
        self._reconnect_at = 0.0
        self._last_reading: ScaleReading | None = None
        self._detector = StabilityDetector(
            tolerance_kg=self.config.stability_tolerance_kg,
            required_samples=self.config.stability_samples,
        )
        self._simulator = SimulatorSource(
            base_weight_kg=self.config.simulator_weight_kg,
            noise_kg=self.config.simulator_noise_kg,
            seed=self.config.simulator_seed,
        )

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    @property
    def mode(self) -> str:
        """Active mode: :data:`MODE_SERIAL` or :data:`MODE_SIMULATOR`."""
        return self.config.mode

    @property
    def is_simulator(self) -> bool:
        """``True`` when weights come from :class:`SimulatorSource`."""
        return self.config.is_simulator

    @property
    def is_connected(self) -> bool:
        """``True`` once a frame has been produced since the last failure."""
        return self._connected

    @property
    def poll_interval_s(self) -> float:
        """Delay the background polling task waits between two reads."""
        return self.config.poll_interval_s

    @property
    def reconnect_interval_s(self) -> float:
        """Cool down before a lost port may be reopened."""
        return self.config.reconnect_interval_s

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def open(self) -> bool:
        """Open the serial port (no-op for the simulator); never raises."""
        if self.is_simulator:
            self._connected = True
            logger.info("Pembaca timbangan berjalan pada mode simulator")
            return True
        return self._ensure_stream() is not None

    def close(self) -> None:
        """Close the serial port; safe to call twice and while polling."""
        was_open = self._stream is not None
        self._close_stream()
        self._connected = False
        self._detector.reset()
        self._last_reading = None
        if was_open:
            logger.info("Port serial %s ditutup", self.config.serial_label)

    def __enter__(self) -> ScaleReader:
        """Open the reader inside a ``with`` block."""
        self.open()
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Always release the port when leaving a ``with`` block."""
        self.close()

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------
    def read_once(self) -> ScaleReading:
        """Return exactly one reading; blocking but never raising."""
        if self.is_simulator:
            return self._read_simulator()
        stream = self._ensure_stream()
        if stream is None:
            return ScaleReading.disconnected()
        try:
            payload = stream.readline()
        except (OSError, ValueError) as exc:
            self._handle_failure(exc)
            return ScaleReading.disconnected()
        if not payload:
            return self._timeout_reading()
        return self.parse(payload)

    def parse(self, raw_frame: str | bytes | None) -> ScaleReading:
        """Parse ``raw_frame`` and update the internal stability detector."""
        sample = parse_indicator_line(raw_frame)
        if sample is None:
            logger.debug("Frame indikator diabaikan (korup/kosong): %r", raw_frame)
            return ScaleReading.no_data(raw_text=_normalise_frame(raw_frame))
        weight = self._apply_zero_band(sample.weight_kg)
        if sample.is_stable is None:
            is_stable = self._detector.feed(weight)
        else:
            is_stable = sample.is_stable
        reading = ScaleReading(
            weight_kg=weight,
            is_stable=is_stable,
            is_connected=True,
            raw_text=sample.raw_text,
        )
        self._last_reading = reading
        self._connected = True
        return reading

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _read_simulator(self) -> ScaleReading:
        """Generate one simulated frame and parse it like a real one."""
        weight = self._simulator.next_weight()
        token = STABLE_TOKEN if self._detector.feed(weight) else UNSTABLE_TOKEN
        self._connected = True
        return self.parse(f"{token},GS,{weight:+.2f}kg")

    def _apply_zero_band(self, weight_kg: Decimal) -> Decimal:
        """Snap weights inside ``zero_band_kg`` to exactly zero."""
        band = self.config.zero_band_kg
        if band > 0 and abs(weight_kg) <= band:
            return Decimal("0.00")
        return weight_kg

    def _timeout_reading(self) -> ScaleReading:
        """Reading returned when the indicator stayed silent for one timeout."""
        last = self._last_reading
        if last is None or not last.is_connected:
            return ScaleReading.no_data()
        return ScaleReading(
            weight_kg=last.weight_kg,
            is_stable=False,
            is_connected=True,
            raw_text="",
        )

    def _ensure_stream(self) -> Any | None:
        """Return the open port, opening it when the cool down has elapsed."""
        if self._stream is not None:
            return self._stream
        now = self._clock()
        if now < self._reconnect_at:
            return None
        try:
            self._stream = self._open_stream()
        except (OSError, ValueError, ScaleConnectionError) as exc:
            logger.warning(
                "Gagal membuka port serial %s (%s)",
                self.config.serial_label,
                exc.__class__.__name__,
            )
            self._stream = None
            self._connected = False
            self._reconnect_at = now + self.config.reconnect_interval_s
            return None
        self._connected = True
        self._reconnect_at = 0.0
        self._detector.reset()
        self._last_reading = None
        logger.info("Port serial %s terbuka", self.config.serial_label)
        return self._stream

    def _open_stream(self) -> Any:
        """Create the underlying serial port object."""
        factory = self._serial_factory
        if factory is None:
            if serial is None:  # pragma: no cover - dependency always installed
                raise ScaleConnectionError(
                    "Pustaka pyserial belum terpasang sehingga port serial "
                    "indikator tidak dapat dibuka."
                )
            factory = serial.Serial
        stream = factory(
            port=self.config.com_port,
            baudrate=self.config.baudrate,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=self.config.read_timeout_s,
            write_timeout=self.config.read_timeout_s,
        )
        reset = getattr(stream, "reset_input_buffer", None)
        if callable(reset):
            try:
                reset()
            except (OSError, ValueError):  # pragma: no cover - optional call
                logger.debug("reset_input_buffer gagal pada port ini")
        return stream

    def _handle_failure(self, exc: BaseException) -> None:
        """Close the broken port and schedule a reconnection attempt."""
        logger.warning(
            "Koneksi indikator timbang terputus (%s)", exc.__class__.__name__
        )
        self._close_stream()
        self._connected = False
        self._detector.reset()
        self._last_reading = None
        self._reconnect_at = self._clock() + self.config.reconnect_interval_s

    def _close_stream(self) -> None:
        """Close and forget the current port, ignoring driver errors."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.close()
        except (OSError, ValueError):  # closing must never raise
            logger.warning(
                "Gagal menutup port serial %s", self.config.serial_label
            )
