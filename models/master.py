"""Master data and weighbridge hardware configuration.

``ScaleConfig`` describes the local PC (Pos Timbang): the indicator serial port,
the two layer load cell tolerance parameters, the shared image storage URL, and
the enable flag plus endpoint of every optional hardware plugin (CCTV, barrier
gate, RFID/ANPR). Weights use ``Numeric(12, 2)`` and the calibration percentage
uses ``Numeric(14, 4)`` so no business value is ever stored as ``float``.

Task T2.1.1 adds the four master data tables of ``20-1-app-blueprint.md``:

* ``vehicle_types`` - fleet type plus the standard empty weight range,
* ``vehicles`` - capitalised plate number (unique) and the standard tare,
* ``partners`` - customers/suppliers used by every ticket,
* ``materials`` - the weighed goods and their unit.

Plate numbers are always stored through :func:`normalize_plate_number`, so
``L 1234 AB`` and ``L-1234-AB`` become the single row ``L1234AB`` (the anti fraud
rule of ``20-2-weighbridge-domain.md`` is also enforced by a ``CHECK`` on the
column, and the weighing screen reuses the same helper).
"""

from __future__ import annotations

import re
from decimal import Decimal
from enum import StrEnum
from typing import Final

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.base import AuditMixin, Base

__all__ = [
    "DEFAULT_MATERIAL_UNIT",
    "DEFAULT_MAX_TARE_KG",
    "DEFAULT_MIN_TARE_KG",
    "MAX_CODE_LENGTH",
    "MAX_NAME_LENGTH",
    "MAX_PLATE_LENGTH",
    "MIN_PLATE_LENGTH",
    "Material",
    "Partner",
    "PartnerType",
    "ScaleConfig",
    "Vehicle",
    "VehicleType",
    "normalize_plate_number",
    "sanitize_plate_number",
]

DEFAULT_COM_PORT: Final = "COM1"
DEFAULT_BAUDRATE: Final = 9600
DEFAULT_LOADCELL_COUNT: Final = 4
DEFAULT_ZERO_BAND_KG: Final = Decimal("0.00")
DEFAULT_STABILITY_TOLERANCE_KG: Final = Decimal("10.00")
DEFAULT_LOADCELL_CAPACITY_KG: Final = Decimal("50000.00")
DEFAULT_LOADCELL_ERROR_PERCENT: Final = Decimal("0.1000")
DEFAULT_MIN_NET_WEIGHT_KG: Final = Decimal("50.00")


class ScaleConfig(AuditMixin, Base):
    """Serial port, calibration, image storage, and plugin configuration."""

    __tablename__ = "scale_configs"
    __table_args__ = (
        CheckConstraint("baudrate > 0", name="baudrate_positive"),
        CheckConstraint("loadcell_count > 0", name="loadcell_count_positive"),
        CheckConstraint("loadcell_capacity_kg > 0", name="loadcell_capacity_positive"),
        CheckConstraint(
            "loadcell_error_percent >= 0",
            name="loadcell_error_percent_non_negative",
        ),
        CheckConstraint(
            "stability_tolerance_kg >= 0",
            name="stability_tolerance_non_negative",
        ),
        CheckConstraint("min_net_weight_kg >= 0", name="min_net_weight_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # --- Indikator timbangan (serial) -------------------------------------
    com_port: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DEFAULT_COM_PORT,
        server_default=DEFAULT_COM_PORT,
        comment="Nama port serial indikator timbangan, contoh COM3.",
    )
    baudrate: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=DEFAULT_BAUDRATE,
        server_default=text(str(DEFAULT_BAUDRATE)),
        comment="Baudrate komunikasi serial indikator.",
    )
    zero_band_kg: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=DEFAULT_ZERO_BAND_KG,
        server_default=text(str(DEFAULT_ZERO_BAND_KG)),
        comment="Ambang berat yang dianggap nol (kg).",
    )
    stability_tolerance_kg: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=DEFAULT_STABILITY_TOLERANCE_KG,
        server_default=text(str(DEFAULT_STABILITY_TOLERANCE_KG)),
        comment="Fluktuasi maksimum agar berat dinyatakan stabil (kg).",
    )

    # --- Kalibrasi 2 lapis load cell --------------------------------------
    loadcell_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=DEFAULT_LOADCELL_COUNT,
        server_default=text(str(DEFAULT_LOADCELL_COUNT)),
        comment="Jumlah load cell terpasang pada jembatan timbang.",
    )
    loadcell_capacity_kg: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=DEFAULT_LOADCELL_CAPACITY_KG,
        server_default=text(str(DEFAULT_LOADCELL_CAPACITY_KG)),
        comment="Kapasitas satu load cell (kg).",
    )
    loadcell_error_percent: Mapped[Decimal] = mapped_column(
        Numeric(14, 4),
        nullable=False,
        default=DEFAULT_LOADCELL_ERROR_PERCENT,
        server_default=text(str(DEFAULT_LOADCELL_ERROR_PERCENT)),
        comment="Toleransi galat load cell dalam persen.",
    )
    min_net_weight_kg: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=DEFAULT_MIN_NET_WEIGHT_KG,
        server_default=text(str(DEFAULT_MIN_NET_WEIGHT_KG)),
        comment="Berat bersih minimum agar tiket dianggap sah (kg).",
    )

    # --- Penyimpanan aset gambar -----------------------------------------
    base_image_url: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Direktori/NAS foto; database hanya menyimpan path relatif.",
    )

    # --- Plugin CCTV ------------------------------------------------------
    cctv_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="Aktifkan snapshot CCTV saat penimbangan.",
    )
    cctv_in_url: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="URL snapshot CCTV arah masuk.",
    )
    cctv_out_url: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="URL snapshot CCTV arah keluar.",
    )

    # --- Plugin Barrier Gate ---------------------------------------------
    gate_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="Aktifkan pengendalian barrier gate otomatis.",
    )
    gate_endpoint_url: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Endpoint HTTP barrier gate.",
    )

    # --- Plugin RFID / ANPR ----------------------------------------------
    rfid_anpr_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="Aktifkan RFID/ANPR untuk auto-suggest plat nomor.",
    )
    rfid_anpr_endpoint: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Endpoint HTTP layanan RFID/ANPR.",
    )

    def __repr__(self) -> str:
        return (
            f"ScaleConfig(id={self.id!r}, com_port={self.com_port!r}, "
            f"baudrate={self.baudrate!r})"
        )


# =============================================================================
# Master data (Task T2.1.1)
# =============================================================================
MAX_PLATE_LENGTH: Final = 12
MIN_PLATE_LENGTH: Final = 3
MAX_NAME_LENGTH: Final = 120
MAX_CODE_LENGTH: Final = 20
DEFAULT_MATERIAL_UNIT: Final = "kg"
DEFAULT_MIN_TARE_KG: Final = Decimal("0.00")
DEFAULT_MAX_TARE_KG: Final = Decimal("30000.00")

_NON_PLATE_CHARACTERS: Final = re.compile(r"[^A-Z0-9]")


def sanitize_plate_number(raw_plate: str | None) -> str:
    """Return ``raw_plate`` in capitals with every space/punctuation removed.

    Unlike :func:`normalize_plate_number` this never raises, so the weighing
    screen can keep a still incomplete value while the operator is typing.
    """
    return _NON_PLATE_CHARACTERS.sub("", (raw_plate or "").upper())


def normalize_plate_number(raw_plate: str | None) -> str:
    """Return the canonical plate number stored in ``vehicles.plate_number``.

    ``L 1234 AB`` and ``L-1234-AB`` both become ``L1234AB``. A ``ValueError``
    with an Indonesian message is raised when the value cannot be a plate
    number, so the weighing screen and the Master Data form share one rule.
    """
    normalized = sanitize_plate_number(raw_plate)
    if not normalized:
        raise ValueError("Nomor polisi wajib diisi (huruf dan angka).")
    if len(normalized) < MIN_PLATE_LENGTH:
        raise ValueError(f"Nomor polisi minimal {MIN_PLATE_LENGTH} karakter.")
    if len(normalized) > MAX_PLATE_LENGTH:
        raise ValueError(f"Nomor polisi maksimal {MAX_PLATE_LENGTH} karakter.")
    return normalized


def _partner_type_values(partner_type: type[StrEnum]) -> list[str]:
    """Return the database values of ``partner_type`` (``CUSTOMER`` as text)."""
    return [member.value for member in partner_type]


class PartnerType(StrEnum):
    """Relationship of a partner: customer, supplier, or both."""

    CUSTOMER = "CUSTOMER"
    SUPPLIER = "SUPPLIER"
    BOTH = "BOTH"


class VehicleType(AuditMixin, Base):
    """Fleet type plus the standard empty weight (tare) range."""

    __tablename__ = "vehicle_types"
    __table_args__ = (
        CheckConstraint("min_tare_kg >= 0", name="min_tare_non_negative"),
        CheckConstraint("max_tare_kg >= 0", name="max_tare_non_negative"),
        CheckConstraint("max_tare_kg >= min_tare_kg", name="tare_range_ordered"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(
        String(60),
        nullable=False,
        unique=True,
        comment="Nama jenis armada, contoh Tronton atau Colt Diesel.",
    )
    min_tare_kg: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=DEFAULT_MIN_TARE_KG,
        server_default=text(str(DEFAULT_MIN_TARE_KG)),
        comment="Batas bawah berat kosong standar (kg).",
    )
    max_tare_kg: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=DEFAULT_MAX_TARE_KG,
        server_default=text(str(DEFAULT_MAX_TARE_KG)),
        comment="Batas atas berat kosong standar (kg).",
    )

    vehicles: Mapped[list[Vehicle]] = relationship(
        back_populates="vehicle_type",
    )

    def __repr__(self) -> str:
        return (
            f"VehicleType(id={self.id!r}, name={self.name!r}, "
            f"min_tare_kg={self.min_tare_kg!r}, max_tare_kg={self.max_tare_kg!r})"
        )


class Partner(AuditMixin, Base):
    """Customer and/or supplier referenced by every weighing ticket."""

    __tablename__ = "partners"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(
        String(MAX_CODE_LENGTH),
        nullable=False,
        unique=True,
        comment="Kode unik relasi, contoh CUST-001.",
    )
    name: Mapped[str] = mapped_column(
        String(MAX_NAME_LENGTH),
        nullable=False,
        index=True,
        comment="Nama perusahaan atau perorangan.",
    )
    partner_type: Mapped[PartnerType] = mapped_column(
        Enum(
            PartnerType,
            name="partner_type",
            native_enum=False,
            length=20,
            create_constraint=True,
            validate_strings=True,
            values_callable=_partner_type_values,
        ),
        nullable=False,
        default=PartnerType.BOTH,
        server_default=PartnerType.BOTH.value,
        index=True,
        comment="Jenis relasi: CUSTOMER, SUPPLIER, atau BOTH.",
    )
    address: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Alamat relasi (opsional).",
    )

    def __repr__(self) -> str:
        return (
            f"Partner(id={self.id!r}, code={self.code!r}, "
            f"partner_type={self.partner_type!r})"
        )


class Vehicle(AuditMixin, Base):
    """Vehicle master: unique capitalised plate number and standard tare."""

    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint(
            "plate_number = upper(plate_number)",
            name="plate_number_upper",
        ),
        CheckConstraint(
            f"length(plate_number) BETWEEN {MIN_PLATE_LENGTH} "
            f"AND {MAX_PLATE_LENGTH}",
            name="plate_number_length",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plate_number: Mapped[str] = mapped_column(
        String(MAX_PLATE_LENGTH),
        nullable=False,
        unique=True,
        index=True,
        comment="Nomor polisi ternormalisasi: kapital, tanpa spasi/tanda baca.",
    )
    vehicle_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("vehicle_types.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Jenis armada; NULL bila belum ditentukan.",
    )
    standard_tare_kg: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        default=None,
        comment="Berat tara standar historis (kg); NULL bila belum diketahui.",
    )
    default_partner_id: Mapped[int | None] = mapped_column(
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Relasi default kendaraan ini; NULL bila belum ditentukan.",
    )

    vehicle_type: Mapped[VehicleType | None] = relationship(lazy="joined")
    default_partner: Mapped[Partner | None] = relationship(lazy="joined")

    def __repr__(self) -> str:
        return (
            f"Vehicle(id={self.id!r}, plate_number={self.plate_number!r}, "
            f"standard_tare_kg={self.standard_tare_kg!r})"
        )


class Material(AuditMixin, Base):
    """Weighed goods (material) and the unit shown on the weighing ticket."""

    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(
        String(MAX_CODE_LENGTH),
        nullable=False,
        unique=True,
        comment="Kode unik material, contoh MTL-001.",
    )
    name: Mapped[str] = mapped_column(
        String(MAX_NAME_LENGTH),
        nullable=False,
        index=True,
        comment="Nama material/barang yang ditimbang.",
    )
    unit: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DEFAULT_MATERIAL_UNIT,
        server_default=DEFAULT_MATERIAL_UNIT,
        comment="Satuan yang tampil pada tiket, contoh kg atau ton.",
    )

    def __repr__(self) -> str:
        return (
            f"Material(id={self.id!r}, code={self.code!r}, name={self.name!r}, "
            f"unit={self.unit!r})"
        )

