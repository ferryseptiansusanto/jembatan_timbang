"""Transaction and audit trail models.

``AuditLog`` records every privileged action (login, void ticket, settings change)
so the report menu and the supervisor can reconstruct who did what and when. The
``user_id`` foreign key uses ``ondelete="SET NULL"`` because audit history must
survive the deletion of an account.

Task T3.2.1 adds ``WeighingTicket``: one row per two stage weighing transaction
(``OPEN`` after Timbang 1, ``CLOSED`` after Timbang 2) including the Surat Jalan
(DO) data and the relative image paths of the document photo (``20-1``/``20-2``).

Task 5.5.1 adds ``TicketPhoto``: one row per captured photo, keyed by the camera
role (``PLATE``/``LOAD``/``DO``), the weighing stage (``IN``/``OUT``) and the
source (``CAMERA``/``UPLOAD``). Because the plate and load cameras fire at both
stages, a ticket owns five photos instead of the two legacy path columns.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.base import AuditMixin, Base
from models.master import MAX_PLATE_LENGTH, MIN_PLATE_LENGTH

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import
    from models.auth import User
    from models.master import Camera, Material, Partner

__all__ = [
    "AuditLog",
    "FlowType",
    "PhotoRole",
    "PhotoSource",
    "PhotoStage",
    "TicketPhoto",
    "TicketStatus",
    "WeighingTicket",
    "build_ticket_no",
]

MAX_TICKET_NO_LENGTH: Final = 20
MAX_DRIVER_NAME_LENGTH: Final = 120
MAX_DO_NUMBER_LENGTH: Final = 50
MAX_RELATIVE_PATH_LENGTH: Final = 255
MAX_VOID_REASON_LENGTH: Final = 255
MAX_DAILY_TICKET_SEQUENCE: Final = 9999
TICKET_NO_PREFIX: Final = "WB"
WEIGHT_QUANTUM: Final = Decimal("0.01")


class TicketStatus(StrEnum):
    """Lifecycle of one weighing ticket."""

    OPEN = "OPEN"
    CLOSED = "CLOSED"
    VOID = "VOID"


class FlowType(StrEnum):
    """Direction of the goods flow, resolved when the ticket is closed."""

    IN = "IN"
    OUT = "OUT"
    ZERO_NET = "ZERO_NET"


def _enum_values(enum_type: type[StrEnum]) -> list[str]:
    """Return the stored values of ``enum_type`` for a ``VARCHAR`` enum."""
    return [member.value for member in enum_type]


TICKET_STATUS_ENUM: Final = Enum(
    TicketStatus,
    name="ticket_status",
    native_enum=False,
    length=20,
    values_callable=_enum_values,
    create_constraint=True,
    validate_strings=True,
    comment="Status tiket: OPEN, CLOSED, atau VOID.",
)
FLOW_TYPE_ENUM: Final = Enum(
    FlowType,
    name="flow_type",
    native_enum=False,
    length=20,
    values_callable=_enum_values,
    create_constraint=True,
    validate_strings=True,
    comment="Arah aliran barang: IN, OUT, atau ZERO_NET.",
)


class PhotoRole(StrEnum):
    """Camera role that produced one ticket photo."""

    PLATE = "PLATE"
    LOAD = "LOAD"
    DO = "DO"


class PhotoStage(StrEnum):
    """Weighing stage in which the photo was captured."""

    IN = "IN"
    OUT = "OUT"


class PhotoSource(StrEnum):
    """Origin of the stored photo file."""

    CAMERA = "CAMERA"
    UPLOAD = "UPLOAD"


PHOTO_ROLE_ENUM: Final = Enum(
    PhotoRole,
    name="photo_role",
    native_enum=False,
    length=10,
    values_callable=_enum_values,
    create_constraint=True,
    validate_strings=True,
    comment="Peran foto: PLATE, LOAD, atau DO.",
)
PHOTO_STAGE_ENUM: Final = Enum(
    PhotoStage,
    name="photo_stage",
    native_enum=False,
    length=10,
    values_callable=_enum_values,
    create_constraint=True,
    validate_strings=True,
    comment="Tahap potret: IN (Timbang 1) atau OUT (Timbang 2).",
)
PHOTO_SOURCE_ENUM: Final = Enum(
    PhotoSource,
    name="photo_source",
    native_enum=False,
    length=10,
    values_callable=_enum_values,
    create_constraint=True,
    validate_strings=True,
    comment="Sumber foto: CAMERA (plugin) atau UPLOAD (berkas operator).",
)


def build_ticket_no(day: date, sequence: int) -> str:
    """Return the ``WB-YYYYMMDD-XXXX`` ticket number of ``day``.

    ``sequence`` is the 1-based counter of the day, so the caller reads the
    latest ticket of ``day`` and adds one (``20-2-weighbridge-domain.md``).
    """
    if sequence < 1:
        raise ValueError("Nomor urut tiket minimal 1.")
    if sequence > MAX_DAILY_TICKET_SEQUENCE:
        raise ValueError(
            "Kuota tiket harian habis (maksimal "
            f"{MAX_DAILY_TICKET_SEQUENCE} tiket per hari)."
        )
    return f"{TICKET_NO_PREFIX}-{day:%Y%m%d}-{sequence:04d}"


class AuditLog(Base):
    """Append only audit trail entry."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Pelaku aksi; NULL bila akun pelaku telah dihapus.",
    )
    action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        comment="Kode aksi, contoh LOGIN, VOID_TICKET, UPDATE_SETTINGS.",
    )
    target_table: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="Nama tabel yang terdampak.",
    )
    target_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Primary key baris yang terdampak.",
    )
    details: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Keterangan tambahan dalam bentuk teks bebas.",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
        comment="Waktu aksi tercatat (zona waktu server).",
    )

    user: Mapped[User | None] = relationship("User", lazy="joined")

    def __repr__(self) -> str:
        return (
            f"AuditLog(id={self.id!r}, action={self.action!r}, "
            f"target_table={self.target_table!r}, target_id={self.target_id!r})"
        )


class WeighingTicket(Base, AuditMixin):
    """One two stage weighing transaction (``OPEN`` -> ``CLOSED``).

    Timbang 1 stores ``weight_1``/``time_1`` and opens the ticket, Timbang 2 adds
    ``weight_2``/``time_2`` and closes it with the computed gross/tare/net pair
    (``20-2-weighbridge-domain.md``). Relative image paths point into the shared
    ``BASE_IMAGE_URL`` folder, never into a binary ``BLOB`` column.
    """

    __tablename__ = "weighing_tickets"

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
        CheckConstraint(
            "weight_1 IS NULL OR weight_1 >= 0",
            name="weight_1_non_negative",
        ),
        CheckConstraint(
            "weight_2 IS NULL OR weight_2 >= 0",
            name="weight_2_non_negative",
        ),
        CheckConstraint(
            "gross_weight IS NULL OR gross_weight >= 0",
            name="gross_weight_non_negative",
        ),
        CheckConstraint(
            "tare_weight IS NULL OR tare_weight >= 0",
            name="tare_weight_non_negative",
        ),
        CheckConstraint(
            "net_weight IS NULL OR net_weight >= 0",
            name="net_weight_non_negative",
        ),
        CheckConstraint(
            "gross_weight IS NULL OR tare_weight IS NULL "
            "OR net_weight IS NULL "
            "OR net_weight = gross_weight - tare_weight",
            name="net_weight_consistent",
        ),
        CheckConstraint(
            "status <> 'VOID' OR void_reason IS NOT NULL",
            name="void_reason_required",
        ),
        Index("ix_weighing_tickets_created_at", "created_at"),
        Index(
            "ix_weighing_tickets_plate_number_status",
            "plate_number",
            "status",
        ),
        # Anti double-open guard (``20-2``): at most one ``OPEN`` ticket per
        # plate, enforced by the database on PostgreSQL and SQLite alike.
        Index(
            "uq_weighing_tickets_open_plate",
            "plate_number",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
            sqlite_where=text("status = 'OPEN'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_no: Mapped[str] = mapped_column(
        String(MAX_TICKET_NO_LENGTH),
        nullable=False,
        unique=True,
        comment="Nomor tiket unik berformat WB-YYYYMMDD-XXXX.",
    )
    plate_number: Mapped[str] = mapped_column(
        String(MAX_PLATE_LENGTH),
        nullable=False,
        index=True,
        comment="Nomor polisi ternormalisasi: kapital, tanpa spasi/tanda baca.",
    )
    driver_name: Mapped[str | None] = mapped_column(
        String(MAX_DRIVER_NAME_LENGTH),
        nullable=True,
        comment="Nama pengemudi; opsional.",
    )
    partner_id: Mapped[int | None] = mapped_column(
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Customer/supplier terkait; NULL bila belum ditentukan.",
    )
    material_id: Mapped[int | None] = mapped_column(
        ForeignKey("materials.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Material/barang yang ditimbang; NULL bila belum ditentukan.",
    )
    do_number: Mapped[str | None] = mapped_column(
        String(MAX_DO_NUMBER_LENGTH),
        nullable=True,
        comment="Nomor Surat Jalan (DO) dari vendor/customer.",
    )
    supplier_weight: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        comment="Berat tercantum pada Surat Jalan (kg).",
    )
    weight_variance: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        comment="Netto - berat Surat Jalan (kg); negatif berarti susut.",
    )
    weight_1: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        comment="Berat Timbang 1 (kg).",
    )
    time_1: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Waktu Timbang 1 (zona waktu server).",
    )
    weight_2: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        comment="Berat Timbang 2 (kg).",
    )
    time_2: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Waktu Timbang 2 (zona waktu server).",
    )
    gross_weight: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        comment="Bruto = max(weight_1, weight_2) dalam kg.",
    )
    tare_weight: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        comment="Tara = min(weight_1, weight_2) dalam kg.",
    )
    net_weight: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
        comment="Netto = bruto - tara dalam kg.",
    )
    flow_type: Mapped[FlowType | None] = mapped_column(
        FLOW_TYPE_ENUM,
        nullable=True,
        comment="IN (bongkar), OUT (muat), atau ZERO_NET (batal muat).",
    )
    status: Mapped[TicketStatus] = mapped_column(
        TICKET_STATUS_ENUM,
        nullable=False,
        default=TicketStatus.OPEN,
        server_default=TicketStatus.OPEN.value,
        comment="Status tiket: OPEN, CLOSED, atau VOID.",
    )
    is_zero_net: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="True bila tiket ditutup sebagai Batal Muat (Task T3.3.1).",
    )
    is_manual_weight: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="True bila berat diisi manual tanpa indikator.",
    )
    operator_in_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Operator yang menangani Timbang 1.",
    )
    operator_out_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Operator yang menangani Timbang 2.",
    )
    override_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Supervisor/Admin yang mengotorisasi override (Task T3.3.1).",
    )
    void_reason: Mapped[str | None] = mapped_column(
        String(MAX_VOID_REASON_LENGTH),
        nullable=True,
        comment="Alasan pembatalan tiket (wajib saat status VOID).",
    )

    partner: Mapped[Partner | None] = relationship(lazy="joined")
    material: Mapped[Material | None] = relationship(lazy="joined")
    photos: Mapped[list[TicketPhoto]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
        order_by="TicketPhoto.captured_at",
    )

    @property
    def is_open(self) -> bool:
        """``True`` while the ticket still waits for Timbang 2."""
        return self.status is TicketStatus.OPEN

    @property
    def is_closed(self) -> bool:
        """``True`` once the ticket is closed (immutable)."""
        return self.status is TicketStatus.CLOSED

    def __repr__(self) -> str:
        return (
            f"WeighingTicket(id={self.id!r}, ticket_no={self.ticket_no!r}, "
            f"plate_number={self.plate_number!r}, status={self.status!r})"
        )


class TicketPhoto(Base, AuditMixin):
    """One stored photo of a weighing ticket (``20-1``/``20-3``).

    A ticket owns up to five rows: ``PLATE`` and ``LOAD`` in both stages plus the
    Surat Jalan document captured at the start of the weighing. ``source`` keeps
    camera snapshots apart from documents the operator picked with the file
    picker, so a digital DO never overwrites the camera evidence. ``path`` is
    relative to ``BASE_IMAGE_URL`` - no binary ``BLOB`` is stored in PostgreSQL.

    The ``uq_weighing_ticket_photos_photo_slot`` constraint allows exactly one
    file per ``(ticket, role, stage, source)`` slot, so retaking a photo updates
    the existing row instead of piling up duplicates.
    """

    __tablename__ = "weighing_ticket_photos"
    __table_args__ = (
        UniqueConstraint(
            "ticket_id",
            "role",
            "stage",
            "source",
            name="uq_weighing_ticket_photos_photo_slot",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("weighing_tickets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Tiket pemilik foto; dihapus bersama tiketnya.",
    )
    camera_id: Mapped[int | None] = mapped_column(
        ForeignKey("cameras.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Kamera asal foto; NULL untuk unggahan operator.",
    )
    role: Mapped[PhotoRole] = mapped_column(
        PHOTO_ROLE_ENUM,
        nullable=False,
        comment="Peran foto: PLATE, LOAD, atau DO.",
    )
    stage: Mapped[PhotoStage] = mapped_column(
        PHOTO_STAGE_ENUM,
        nullable=False,
        comment="Tahap potret: IN (Timbang 1) atau OUT (Timbang 2).",
    )
    source: Mapped[PhotoSource] = mapped_column(
        PHOTO_SOURCE_ENUM,
        nullable=False,
        comment="Sumber foto: CAMERA atau UPLOAD.",
    )
    path: Mapped[str] = mapped_column(
        String(MAX_RELATIVE_PATH_LENGTH),
        nullable=False,
        comment="Path relatif berkas foto di dalam BASE_IMAGE_URL.",
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment="Waktu foto diambil (zona waktu server).",
    )

    ticket: Mapped[WeighingTicket] = relationship(back_populates="photos")
    camera: Mapped[Camera | None] = relationship(back_populates="photos")

    def __repr__(self) -> str:
        return (
            f"TicketPhoto(id={self.id!r}, ticket_id={self.ticket_id!r}, "
            f"role={self.role!r}, stage={self.stage!r}, "
            f"source={self.source!r})"
        )
