"""Database behaviour of ``HistoryLogic`` on an isolated SQLite database.

An in-memory SQLite engine (``StaticPool`` plus ``PRAGMA foreign_keys=ON``) keeps
the filtering, recap aggregation, photo preview, receipt reprint, and Excel/PDF
export cases fast and independent of the PostgreSQL test server
(``06-testing-pytest.md``). ``Base.metadata.create_all()`` is only used inside
this fixture.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from core.config import PROJECT_ROOT, Settings
from core.exceptions import ReportError
from models.auth import User, UserRole
from models.base import Base
from models.master import Material, Partner, PartnerType, ScaleConfig
from models.transaction import (
    AuditLog,
    FlowType,
    PhotoRole,
    PhotoSource,
    PhotoStage,
    TicketPhoto,
    TicketStatus,
    WeighingTicket,
)
from modules.history import history_logic
from modules.history.history_logic import (
    AUDIT_ACTION_EXPORT,
    AUDIT_ACTION_PRINT,
    HistoryLogic,
)
from modules.history.history_state import (
    EXPORT_PDF,
    EXPORT_XLSX,
    GROUP_MATERIAL,
    GROUP_PARTNER,
    PHOTO_KIND_DO,
    PHOTO_KIND_LOAD_OUT,
    PHOTO_KIND_PLATE_IN,
    TAB_RECAP,
    HistoryState,
)

BASE_IMAGE_FOLDER = "D:/timbang/images"
FIXED_NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Isolated in-memory SQLite engine with every model table created."""
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, future=True
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Session bound to the isolated engine."""
    with Session(bind=engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings double with a company name and a local image folder."""
    return cast(
        Settings,
        SimpleNamespace(
            company_name="PT Uji Timbang",
            base_image_url=str(tmp_path / "images"),
        ),
    )


@pytest.fixture
def state() -> HistoryState:
    """Empty state used by every logic case."""
    return HistoryState()


@pytest.fixture
def logic(
    state: HistoryState,
    session: Session,
    settings: Settings,
    tmp_path: Path,
) -> HistoryLogic:
    """Logic layer writing its reports into ``tmp_path`` with a fixed clock."""
    return HistoryLogic(
        state,
        session,
        settings=settings,
        clock=lambda: FIXED_NOW,
        export_dir=tmp_path / "exports",
    )


PHOTO_FOLDER = "2026/12"
DO_PATH = f"{PHOTO_FOLDER}/WB-20261208-0001_DO_in.jpg"
PLATE_IN_PATH = f"{PHOTO_FOLDER}/WB-20261208-0001_PLATE_in.jpg"
LOAD_OUT_PATH = f"{PHOTO_FOLDER}/WB-20261208-0001_LOAD_out.jpg"


def make_photo(
    role: PhotoRole,
    stage: PhotoStage,
    path: str,
    source: PhotoSource = PhotoSource.CAMERA,
) -> TicketPhoto:
    """Build one stored photo row of a ticket."""
    return TicketPhoto(role=role, stage=stage, source=source, path=path)


def default_photos() -> list[TicketPhoto]:
    """Surat Jalan upload plus the plate and load camera snapshots."""
    return [
        make_photo(PhotoRole.DO, PhotoStage.IN, DO_PATH, PhotoSource.UPLOAD),
        make_photo(PhotoRole.PLATE, PhotoStage.IN, PLATE_IN_PATH),
        make_photo(PhotoRole.LOAD, PhotoStage.OUT, LOAD_OUT_PATH),
    ]


def make_ticket(**overrides: Any) -> WeighingTicket:
    """Build a valid ticket row; closed tickets get a consistent gross/tare."""
    values: dict[str, Any] = {
        "ticket_no": "WB-20261208-0001",
        "plate_number": "B1234XY",
        "status": TicketStatus.CLOSED,
        "flow_type": FlowType.IN,
        "time_1": datetime(2026, 12, 8, 8, 0, tzinfo=UTC),
        "time_2": datetime(2026, 12, 8, 9, 0, tzinfo=UTC),
        "weight_1": Decimal("20500.00"),
        "weight_2": Decimal("8250.00"),
        "gross_weight": Decimal("20500.00"),
        "tare_weight": Decimal("8250.00"),
        "net_weight": Decimal("12250.00"),
        "supplier_weight": Decimal("12300.00"),
        "weight_variance": Decimal("-50.00"),
        "do_number": "DO-2026-001",
        "driver_name": "Budi",
        "photos": default_photos(),
    }
    values.update(overrides)
    return WeighingTicket(**values)


@pytest.fixture
def data(session: Session) -> SimpleNamespace:
    """Seed two partners, two materials, two users, and five tickets."""
    partner_sumber = Partner(
        code="CUST-001", name="PT Sumber Makmur", partner_type=PartnerType.CUSTOMER
    )
    partner_batu = Partner(
        code="SUP-001", name="PT Batu Jaya", partner_type=PartnerType.SUPPLIER
    )
    material_pasir = Material(code="MTL-001", name="Pasir Beton", unit="kg")
    material_batu = Material(code="MTL-002", name="Batu Split", unit="kg")
    operator = User(
        username="operator1",
        full_name="Budi Santoso",
        password_hash="hash",
        pin_hash="pin",
        role=UserRole.OPERATOR,
    )
    supervisor = User(
        username="spv1",
        full_name="Sari Dewi",
        password_hash="hash",
        pin_hash="pin",
        role=UserRole.SUPERVISOR,
    )
    session.add_all(
        [
            partner_sumber,
            partner_batu,
            material_pasir,
            material_batu,
            operator,
            supervisor,
            ScaleConfig(base_image_url=None),
        ]
    )
    session.flush()

    closed = make_ticket(
        ticket_no="WB-20261208-0001",
        plate_number="B1234XY",
        partner_id=partner_sumber.id,
        material_id=material_pasir.id,
        operator_in_id=operator.id,
        operator_out_id=supervisor.id,
    )
    outbound = make_ticket(
        ticket_no="WB-20261207-0002",
        plate_number="B9999ZZ",
        status=TicketStatus.CLOSED,
        flow_type=FlowType.OUT,
        partner_id=partner_batu.id,
        material_id=material_batu.id,
        time_1=datetime(2026, 12, 7, 14, 0, tzinfo=UTC),
        time_2=datetime(2026, 12, 7, 15, 0, tzinfo=UTC),
        weight_1=Decimal("12000.00"),
        weight_2=Decimal("30000.00"),
        gross_weight=Decimal("30000.00"),
        tare_weight=Decimal("12000.00"),
        net_weight=Decimal("18000.00"),
        supplier_weight=None,
        weight_variance=None,
        do_number=None,
        photos=[],
    )
    open_ticket = make_ticket(
        ticket_no="WB-20261209-0003",
        plate_number="B5555AA",
        status=TicketStatus.OPEN,
        flow_type=None,
        partner_id=partner_sumber.id,
        material_id=material_pasir.id,
        time_1=datetime(2026, 12, 9, 7, 0, tzinfo=UTC),
        time_2=None,
        weight_1=Decimal("9000.00"),
        weight_2=None,
        gross_weight=None,
        tare_weight=None,
        net_weight=None,
        supplier_weight=None,
        weight_variance=None,
        do_number=None,
        photos=[],
    )
    void_ticket = make_ticket(
        ticket_no="WB-20261206-0004",
        plate_number="B7777CC",
        status=TicketStatus.VOID,
        flow_type=None,
        time_1=datetime(2026, 12, 6, 8, 0, tzinfo=UTC),
        time_2=None,
        weight_1=Decimal("10000.00"),
        weight_2=None,
        gross_weight=None,
        tare_weight=None,
        net_weight=None,
        supplier_weight=None,
        weight_variance=None,
        void_reason="Salah input plat nomor.",
        do_number=None,
        photos=[],
    )
    zero_net = make_ticket(
        ticket_no="WB-20261205-0005",
        plate_number="B2222DD",
        partner_id=partner_sumber.id,
        material_id=material_pasir.id,
        time_1=datetime(2026, 12, 5, 8, 0, tzinfo=UTC),
        time_2=datetime(2026, 12, 5, 8, 30, tzinfo=UTC),
        weight_1=Decimal("12000.00"),
        weight_2=Decimal("12000.00"),
        gross_weight=Decimal("12000.00"),
        tare_weight=Decimal("12000.00"),
        net_weight=Decimal("0.00"),
        supplier_weight=None,
        weight_variance=None,
        is_zero_net=True,
        do_number=None,
        photos=[],
    )
    session.add_all([closed, outbound, open_ticket, void_ticket, zero_net])
    session.commit()

    return SimpleNamespace(
        partner_sumber_id=partner_sumber.id,
        partner_batu_id=partner_batu.id,
        material_pasir_id=material_pasir.id,
        material_batu_id=material_batu.id,
        operator_id=operator.id,
        closed_id=closed.id,
        outbound_id=outbound.id,
        open_id=open_ticket.id,
        zero_net_id=zero_net.id,
    )


def ticket_nos(state: HistoryState) -> list[str]:
    """Return the ticket numbers currently displayed by the state."""
    return [row.ticket_no for row in state.tickets]


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
def test_load_reference_data_fills_the_dropdowns(
    logic: HistoryLogic,
    state: HistoryState,
    settings: Settings,
    data: SimpleNamespace,
) -> None:
    logic.load_reference_data()

    assert [option.label for option in state.partner_options] == [
        "SUP-001 - PT Batu Jaya",
        "CUST-001 - PT Sumber Makmur",
    ]
    assert [option.value for option in state.partner_options] == [
        data.partner_batu_id,
        data.partner_sumber_id,
    ]
    assert [option.label for option in state.material_options] == [
        "MTL-002 - Batu Split",
        "MTL-001 - Pasir Beton",
    ]
    assert state.base_image_url == settings.base_image_url


# ---------------------------------------------------------------------------
# Querying and filtering
# ---------------------------------------------------------------------------
def test_refresh_loads_every_ticket_newest_first(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.refresh() is True

    assert ticket_nos(state) == [
        "WB-20261209-0003",
        "WB-20261208-0001",
        "WB-20261207-0002",
        "WB-20261206-0004",
        "WB-20261205-0005",
    ]
    assert state.ticket_count == 5
    assert state.truncated is False
    assert state.is_busy is False
    assert state.error_message == ""


def test_refresh_truncates_the_table_at_the_row_limit(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.row_limit = 2

    assert logic.refresh_tickets() is True

    assert len(state.tickets) == 2
    assert state.truncated is True


def test_filter_by_a_partial_plate_number(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.plate_text = " 9999-zz "

    assert logic.refresh_tickets() is True

    assert ticket_nos(state) == ["WB-20261207-0002"]


def test_filter_by_status(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.status_filter = "OPEN"

    assert logic.refresh_tickets() is True

    assert ticket_nos(state) == ["WB-20261209-0003"]


def test_filter_by_partner_and_material(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.partner_key = str(data.partner_batu_id)
    assert logic.refresh_tickets() is True
    assert ticket_nos(state) == ["WB-20261207-0002"]

    state.partner_key = ""
    state.material_key = str(data.material_pasir_id)
    assert logic.refresh_tickets() is True
    assert ticket_nos(state) == [
        "WB-20261209-0003",
        "WB-20261208-0001",
        "WB-20261205-0005",
    ]


def test_filter_by_a_single_day_period(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.date_from_text = "07/12/2026"
    state.date_to_text = "07/12/2026"

    assert logic.refresh_tickets() is True

    assert ticket_nos(state) == ["WB-20261207-0002"]


def test_inverted_period_is_reported_without_crashing(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.date_from_text = "09/12/2026"
    state.date_to_text = "08/12/2026"

    assert logic.refresh_tickets() is False

    assert "Tanggal awal tidak boleh melebihi" in state.error_message
    assert state.tickets == []


def test_invalid_status_is_rejected(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.status_filter = "LUNAS"

    assert logic.refresh_tickets() is False

    assert state.error_message == "Status tiket tidak dikenal."


def test_invalid_dropdown_key_is_rejected(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.material_key = "bukan-angka"

    assert logic.refresh_tickets() is False

    assert state.error_message == "Material tidak valid."


# ---------------------------------------------------------------------------
# Recap aggregation
# ---------------------------------------------------------------------------
def test_refresh_recap_only_counts_closed_tickets(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.group_by = GROUP_MATERIAL
    assert logic.refresh_tickets() is True

    assert logic.refresh_recap() is True
    assert state.recap is not None
    recap = state.recap

    assert recap.ticket_count == 3
    assert recap.net_weight_kg == Decimal("30250.00")
    assert recap.supplier_weight_kg == Decimal("12300.00")
    assert recap.variance_kg == Decimal("-50.00")
    assert recap.zero_net_count == 1
    assert recap.period_label == "Selesai"
    assert [group.label for group in recap.rows] == [
        "Batu Split",
        "Pasir Beton",
    ]


def test_change_group_regroups_the_recap(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.group_by = GROUP_MATERIAL
    assert logic.refresh_recap() is True

    assert logic.change_group(GROUP_PARTNER) is True

    assert state.group_by == GROUP_PARTNER
    assert state.recap is not None
    assert [group.label for group in state.recap.rows] == [
        "PT Batu Jaya",
        "PT Sumber Makmur",
    ]
    # Re-selecting the active grouping reuses the cached report.
    assert logic.change_group(GROUP_PARTNER) is True


def test_change_group_rejects_an_unknown_grouping(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.change_group("driver") is False

    assert state.error_message == "Pengelompokan rekapitulasi tidak dikenal."


def test_reset_filters_restores_every_ticket(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.plate_text = "9999"
    assert logic.refresh_tickets() is True
    assert state.ticket_count == 1

    assert logic.reset_filters() is True

    assert state.plate_text == ""
    assert state.ticket_count == 5
    assert state.recap is not None


# ---------------------------------------------------------------------------
# Selection and tabs
# ---------------------------------------------------------------------------
def test_select_ticket_keeps_only_known_rows(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.refresh_tickets() is True

    assert logic.select_ticket(data.closed_id) is True
    assert state.selected_ticket is not None
    assert state.selected_ticket.ticket_no == "WB-20261208-0001"

    assert logic.select_ticket(999_999) is False
    assert state.error_message == "Tiket yang dipilih tidak ada pada daftar."


def test_switch_tab_activates_the_recap_tab(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.switch_tab(TAB_RECAP) is True
    assert state.active_tab == TAB_RECAP

    assert logic.switch_tab("riwayat") is False
    assert "Tab laporan tidak dikenal" in state.error_message


# ---------------------------------------------------------------------------
# Photo preview
# ---------------------------------------------------------------------------
def test_preview_photo_with_a_remote_base_url(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.base_image_url = "http://server/gambar"

    assert logic.refresh_tickets() is True
    preview = logic.preview_photo(data.closed_id, PHOTO_KIND_PLATE_IN)

    assert preview is not None
    assert preview.ticket_no == "WB-20261208-0001"
    assert preview.label == "Foto Nomor Polisi Timbang 1"
    assert preview.is_remote is True
    assert preview.exists is True
    assert preview.is_missing is False
    assert preview.source == f"http://server/gambar/{PLATE_IN_PATH}"
    assert state.has_photo_preview is True


def test_preview_photo_finds_a_file_in_the_shared_folder(
    logic: HistoryLogic,
    state: HistoryState,
    settings: Settings,
    data: SimpleNamespace,
) -> None:
    target = Path(settings.base_image_url) / DO_PATH

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"jpeg")

    preview = logic.preview_photo(data.closed_id)

    assert preview is not None
    assert preview.exists is True
    assert preview.is_remote is False
    assert preview.caption
    assert state.error_message == ""


def test_preview_photo_reports_a_missing_file(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    preview = logic.preview_photo(data.closed_id)

    assert preview is not None
    assert preview.exists is False
    assert preview.is_missing is True
    assert preview.dialog_title
    assert state.error_message == (
        "Berkas foto tidak ditemukan pada folder gambar bersama."
    )


def test_preview_photo_without_a_snapshot(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.preview_photo(data.open_id, PHOTO_KIND_PLATE_IN) is None

    assert "tidak tersedia untuk tiket ini." in state.error_message
    assert state.has_photo_preview is False


def test_ticket_row_exposes_every_stored_photo(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.refresh_tickets() is True
    row = next(r for r in state.tickets if r.ticket_id == data.closed_id)

    assert row.photo_path(PHOTO_KIND_DO) == DO_PATH
    assert row.photo_path(PHOTO_KIND_PLATE_IN) == PLATE_IN_PATH
    assert row.photo_path(PHOTO_KIND_LOAD_OUT) == LOAD_OUT_PATH
    assert row.has_photo(PHOTO_KIND_DO) is True


def test_preview_photo_requires_a_selected_ticket(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.preview_photo() is None

    assert state.error_message == "Pilih tiket pada tabel riwayat terlebih dahulu."


def test_preview_photo_rejects_an_unknown_kind(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.preview_photo(data.closed_id, "SELFIE") is None

    assert state.error_message == "Jenis foto tidak dikenal."


def test_preview_photo_of_a_deleted_ticket(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.preview_photo(999_999) is None

    assert state.error_message == "Tiket tidak ditemukan atau sudah dihapus."


# ---------------------------------------------------------------------------
# Receipt reprint
# ---------------------------------------------------------------------------
def test_reprint_receipt_writes_a_pdf_and_audits_the_action(
    logic: HistoryLogic,
    state: HistoryState,
    session: Session,
    data: SimpleNamespace,
) -> None:
    logic.attach_user(data.operator_id, UserRole.OPERATOR.value)

    written = logic.reprint_receipt(data.closed_id)

    assert written is not None
    assert written.is_file()
    assert written.parent == logic.receipt_dir
    assert written.suffix == ".pdf"
    assert "WB-20261208-0001" in state.success_message

    audit = session.scalars(select(AuditLog)).one()
    assert audit.action == AUDIT_ACTION_PRINT
    assert audit.user_id == data.operator_id
    assert audit.target_id == data.closed_id
    assert audit.details == "Cetak ulang struk WB-20261208-0001"


def test_reprint_receipt_of_a_missing_ticket(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.reprint_receipt(999_999) is None

    assert state.error_message == "Tiket tidak ditemukan atau sudah dihapus."


def test_audit_failure_does_not_block_the_reprint(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(_operation: Any) -> None:
        raise RuntimeError("audit database mati")

    monkeypatch.setattr(logic, "_mutate", boom)

    written = logic.reprint_receipt(data.closed_id)

    assert written is not None
    assert written.is_file()


# ---------------------------------------------------------------------------
# Recap export
# ---------------------------------------------------------------------------
def test_export_recap_writes_an_excel_file(
    logic: HistoryLogic,
    state: HistoryState,
    session: Session,
    data: SimpleNamespace,
) -> None:
    logic.attach_user(data.operator_id, UserRole.SUPERVISOR.value)
    state.group_by = GROUP_PARTNER
    assert logic.refresh_recap() is True

    written = logic.export_recap(EXPORT_XLSX)

    assert written is not None
    assert written.is_file()
    assert written.parent == logic.export_dir
    assert written.suffix == ".xlsx"
    assert state.last_export_path == str(written)
    assert "berhasil diekspor" in state.success_message

    audit = session.scalars(select(AuditLog)).one()
    assert audit.action == AUDIT_ACTION_EXPORT
    assert audit.target_id is None
    assert "3 tiket" in audit.details


def test_export_recap_writes_a_pdf_file(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.refresh_recap() is True

    written = logic.export_recap(EXPORT_PDF)

    assert written is not None
    assert written.is_file()
    assert written.suffix == ".pdf"


def test_export_recap_without_a_summary_is_rejected(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.export_recap() is None

    assert state.error_message == (
        "Rekapitulasi belum tersedia. Muat data terlebih dahulu."
    )


def test_export_recap_of_an_empty_period_is_rejected(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    state.date_from_text = "01/01/2020"
    state.date_to_text = "02/01/2020"
    assert logic.refresh_recap() is True

    assert logic.export_recap(EXPORT_XLSX) is None

    assert "Rekapitulasi belum tersedia" in state.error_message


def test_export_recap_rejects_an_unknown_format(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
) -> None:
    assert logic.refresh_recap() is True

    assert logic.export_recap("csv") is None

    assert state.error_message == "Format ekspor tidak dikenal."


def test_export_recap_translates_a_report_error(
    logic: HistoryLogic,
    state: HistoryState,
    data: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert logic.refresh_recap() is True

    def boom(*_args: Any, **_kwargs: Any) -> Path:
        raise ReportError("Berkas rekap sedang dipakai aplikasi lain.")

    monkeypatch.setattr(history_logic, "write_recap_xlsx", boom)

    assert logic.export_recap(EXPORT_XLSX) is None

    assert state.error_message == "Berkas rekap sedang dipakai aplikasi lain."
    assert state.last_export_path == ""


# ---------------------------------------------------------------------------
# Construction guards
# ---------------------------------------------------------------------------
def test_refresh_requires_a_history_state(
    session: Session,
    settings: Settings,
    tmp_path: Path,
) -> None:
    logic = HistoryLogic(None, session, settings=settings, export_dir=tmp_path)

    with pytest.raises(ValueError, match="State laporan belum siap digunakan."):
        logic.refresh()


def test_default_directories_live_under_the_project_root(
    state: HistoryState,
    settings: Settings,
) -> None:
    logic = HistoryLogic(state, settings=settings)

    assert logic.export_dir == PROJECT_ROOT / "exports"
    assert logic.receipt_dir == logic.export_dir / "receipts"




