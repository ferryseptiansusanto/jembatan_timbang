"""Unit tests for the pure helpers of ``HistoryLogic`` (Task T5.1.1).

These cases never open a database session: filtering math, path resolution, and
recap aggregation are exercised headlessly so the business rules of the *Laporan*
menu stay verifiable without PostgreSQL or a Flet window
(``06-testing-pytest.md``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from models.transaction import (
    FlowType,
    PhotoRole,
    PhotoSource,
    PhotoStage,
    TicketStatus,
)
from modules.history.history_logic import (
    build_date_bounds,
    build_export_file_name,
    build_photo_paths,
    build_recap_summary,
    build_receipt,
    build_ticket_row,
    describe_filter,
    normalise_plate_filter,
    parse_date_text,
    parse_optional_int,
    photo_kind_of,
    recap_group_key,
    resolve_photo_source,
)
from modules.history.history_state import (
    GROUP_MATERIAL,
    GROUP_PARTNER,
    GROUP_PERIOD,
    PHOTO_KIND_DO,
    PHOTO_KIND_LOAD_IN,
    PHOTO_KIND_LOAD_OUT,
    PHOTO_KIND_PLATE_IN,
    PHOTO_KIND_PLATE_OUT,
    ChoiceOption,
    HistoryState,
    TicketFilter,
    TicketRow,
)

TICKET_NO = "WB-20261208-0001"


def photo(
    role: PhotoRole,
    stage: PhotoStage,
    path: str,
    source: PhotoSource = PhotoSource.CAMERA,
) -> SimpleNamespace:
    """Stand-in for one ``TicketPhoto`` row of the ticket."""
    return SimpleNamespace(role=role, stage=stage, source=source, path=path)


def fake_ticket(**overrides: Any) -> SimpleNamespace:
    """Stand-in for a ``WeighingTicket`` row loaded by the logic layer."""
    values: dict[str, Any] = {
        "id": 7,
        "ticket_no": TICKET_NO,
        "plate_number": "B1234XY",
        "driver_name": "Budi",
        "partner": SimpleNamespace(name="PT Sumber Makmur"),
        "material": SimpleNamespace(name="Pasir Beton"),
        "do_number": "DO-2026-001",
        "status": TicketStatus.CLOSED,
        "flow_type": FlowType.IN,
        "time_1": datetime(2026, 12, 8, 8, 30, tzinfo=UTC),
        "time_2": datetime(2026, 12, 8, 9, 15, tzinfo=UTC),
        "weight_1": Decimal("20500.00"),
        "weight_2": Decimal("8250.00"),
        "gross_weight": Decimal("20500.00"),
        "tare_weight": Decimal("8250.00"),
        "net_weight": Decimal("12250.00"),
        "supplier_weight": Decimal("12300.00"),
        "weight_variance": Decimal("-50.00"),
        "is_manual_weight": False,
        "is_zero_net": False,
        "override_by": None,
        "photos": [
            photo(
                PhotoRole.DO,
                PhotoStage.IN,
                "2026/12/WB-20261208-0001_DO_in.jpg",
                PhotoSource.UPLOAD,
            ),
            photo(
                PhotoRole.PLATE,
                PhotoStage.IN,
                "2026/12/WB-20261208-0001_PLATE_in.jpg",
            ),
        ],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def row(**overrides: Any) -> TicketRow:
    """History row used by the recap aggregation cases."""
    values: dict[str, Any] = {
        "ticket_id": 1,
        "ticket_no": TICKET_NO,
        "plate_number": "B1234XY",
        "material_name": "Pasir Beton",
        "partner_name": "PT Sumber Makmur",
        "time_in": datetime(2026, 12, 8, 8, 30, tzinfo=UTC),
        "net_kg": Decimal("12000.00"),
        "supplier_weight_kg": Decimal("12050.00"),
        "weight_variance_kg": Decimal("-50.00"),
    }
    values.update(overrides)
    return TicketRow(**values)


# ---------------------------------------------------------------------------
# parse_date_text
# ---------------------------------------------------------------------------
def test_parse_date_text_accepts_the_three_supported_formats() -> None:
    assert parse_date_text("08/12/2026", "Tanggal awal") == date(2026, 12, 8)
    assert parse_date_text("2026-12-08", "Tanggal awal") == date(2026, 12, 8)
    assert parse_date_text("08-12-2026", "Tanggal awal") == date(2026, 12, 8)
    assert parse_date_text("  08/12/2026  ", "Tanggal awal") == date(2026, 12, 8)


@pytest.mark.parametrize("raw", ["", "   "])
def test_parse_date_text_treats_blank_as_unset(raw: str) -> None:
    assert parse_date_text(raw, "Tanggal awal") is None


@pytest.mark.parametrize("raw", ["31/02/2026", "kemarin", "08.12.2026"])
def test_parse_date_text_rejects_an_invalid_date(raw: str) -> None:
    with pytest.raises(ValueError, match="Tanggal akhir harus berformat"):
        parse_date_text(raw, "Tanggal akhir")


# ---------------------------------------------------------------------------
# parse_optional_int
# ---------------------------------------------------------------------------
def test_parse_optional_int_reads_a_dropdown_key() -> None:
    assert parse_optional_int("3", "Relasi") == 3
    assert parse_optional_int(" 4 ", "Relasi") == 4
    assert parse_optional_int("", "Relasi") is None


@pytest.mark.parametrize("raw", ["abc", "0", "-2", "1.5"])
def test_parse_optional_int_rejects_invalid_keys(raw: str) -> None:
    with pytest.raises(ValueError, match="Material tidak valid"):
        parse_optional_int(raw, "Material")


# ---------------------------------------------------------------------------
# normalise_plate_filter
# ---------------------------------------------------------------------------
def test_normalise_plate_filter_strips_punctuation_and_spaces() -> None:
    assert normalise_plate_filter(" b 1234-xy. ") == "B1234XY"
    assert normalise_plate_filter("") == ""


# ---------------------------------------------------------------------------
# build_date_bounds
# ---------------------------------------------------------------------------
def test_build_date_bounds_without_a_period() -> None:
    assert build_date_bounds(TicketFilter()) == (None, None)


def test_build_date_bounds_covers_the_whole_last_day() -> None:
    start, end = build_date_bounds(
        TicketFilter(date_from=date(2026, 12, 1), date_to=date(2026, 12, 8))
    )

    assert start == datetime(2026, 12, 1, tzinfo=UTC)
    assert end == datetime(2026, 12, 9, tzinfo=UTC)


def test_build_date_bounds_allows_an_open_ended_period() -> None:
    assert build_date_bounds(TicketFilter(date_from=date(2026, 12, 1))) == (
        datetime(2026, 12, 1, tzinfo=UTC),
        None,
    )
    assert build_date_bounds(TicketFilter(date_to=date(2026, 12, 8))) == (
        None,
        datetime(2026, 12, 9, tzinfo=UTC),
    )


def test_build_date_bounds_rejects_an_inverted_period() -> None:
    with pytest.raises(ValueError, match="Tanggal awal tidak boleh melebihi"):
        build_date_bounds(
            TicketFilter(
                date_from=date(2026, 12, 9),
                date_to=date(2026, 12, 8),
            )
        )


# ---------------------------------------------------------------------------
# describe_filter
# ---------------------------------------------------------------------------
def test_describe_filter_without_restrictions() -> None:
    assert describe_filter(TicketFilter(), HistoryState()) == "Semua tiket"


def test_describe_filter_lists_every_restriction() -> None:
    state = HistoryState()
    state.set_reference_options(
        [ChoiceOption(value=1, label="CUST-001 - PT Sumber Makmur")],
        [ChoiceOption(value=2, label="MTL-001 - Pasir Beton")],
    )
    state.partner_key = "1"
    state.material_key = "2"

    description = describe_filter(
        TicketFilter(
            date_from=date(2026, 12, 1),
            date_to=date(2026, 12, 8),
            plate_number="B1234XY",
            status=TicketStatus.CLOSED.value,
        ),
        state,
    )

    assert description == (
        "Periode 01/12/2026 s/d 08/12/2026 | Plat B1234XY | Selesai | "
        "Relasi CUST-001 - PT Sumber Makmur | Material MTL-001 - Pasir Beton"
    )


# ---------------------------------------------------------------------------
# resolve_photo_source
# ---------------------------------------------------------------------------
def test_resolve_photo_source_keeps_a_remote_camera_url() -> None:
    source, is_remote = resolve_photo_source(
        "http://cctv.local/snap.jpg",
        "D:/timbang/images",
    )

    assert (source, is_remote) == ("http://cctv.local/snap.jpg", True)


def test_resolve_photo_source_joins_a_remote_base_url() -> None:
    source, is_remote = resolve_photo_source(
        "/2026/12/sj.jpg",
        "http://server/gambar/",
    )

    assert (source, is_remote) == ("http://server/gambar/2026/12/sj.jpg", True)


def test_resolve_photo_source_joins_a_local_base_folder() -> None:
    source, is_remote = resolve_photo_source(
        "2026/12/sj.jpg",
        "D:/timbang/images",
    )

    assert is_remote is False
    assert source.replace("\\", "/") == "D:/timbang/images/2026/12/sj.jpg"


@pytest.mark.parametrize(
    ("relative_path", "message"),
    [
        ("", "Path foto tidak tersedia"),
        ("D:/timbang/images/sj.jpg", "Path foto harus relatif"),
        ("../../secret.jpg", "Path foto tidak boleh keluar"),
        ("..\\secret.jpg", "Path foto tidak boleh keluar"),
    ],
)
def test_resolve_photo_source_rejects_unsafe_paths(
    relative_path: str,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        resolve_photo_source(relative_path, "D:/timbang/images")


# ---------------------------------------------------------------------------
# build_export_file_name
# ---------------------------------------------------------------------------
def test_build_export_file_name_is_timestamped() -> None:
    moment = datetime(2026, 12, 8, 10, 5, 30)

    assert (
        build_export_file_name("rekap_penimbangan", "xlsx", moment)
        == "rekap_penimbangan_20261208_100530.xlsx"
    )


def test_build_export_file_name_converts_an_aware_timestamp() -> None:
    moment = datetime(2026, 12, 8, 10, 5, 30, tzinfo=UTC)
    local = moment.astimezone().strftime("%Y%m%d_%H%M%S")

    assert (
        build_export_file_name("struk_WB", "pdf", moment)
        == f"struk_WB_{local}.pdf"
    )


# ---------------------------------------------------------------------------
# build_ticket_row / build_receipt
# ---------------------------------------------------------------------------
def test_build_ticket_row_maps_every_column() -> None:
    ticket_row = build_ticket_row(fake_ticket(override_by=99))

    assert ticket_row.ticket_id == 7
    assert ticket_row.partner_name == "PT Sumber Makmur"
    assert ticket_row.material_name == "Pasir Beton"
    assert ticket_row.status == "CLOSED"
    assert ticket_row.flow_type == "IN"
    assert ticket_row.net_kg == Decimal("12250.00")
    assert ticket_row.weight_variance_kg == Decimal("-50.00")
    assert ticket_row.is_overridden is True
    assert ticket_row.has_do_photo is True
    assert ticket_row.has_photo(PHOTO_KIND_PLATE_IN) is True
    assert ticket_row.has_photo(PHOTO_KIND_PLATE_OUT) is False


def test_build_ticket_row_handles_blank_optional_columns() -> None:
    ticket_row = build_ticket_row(
        fake_ticket(
            driver_name=None,
            partner=None,
            material=None,
            do_number=None,
            flow_type=None,
            time_2=None,
            net_weight=None,
            photos=None,
        )
    )

    assert ticket_row.driver_name == ""
    assert ticket_row.partner_display == "-"
    assert ticket_row.material_display == "-"
    assert ticket_row.do_number_display == "Belum diisi"
    assert ticket_row.flow_display == "Belum ditentukan"
    assert ticket_row.time_out is None
    assert ticket_row.net_display == "-"
    assert ticket_row.has_do_photo is False


def test_photo_kind_of_maps_every_role_and_stage() -> None:
    assert photo_kind_of("DO", "IN") == PHOTO_KIND_DO
    assert photo_kind_of("DO", "OUT") == PHOTO_KIND_DO
    assert photo_kind_of("PLATE", "IN") == PHOTO_KIND_PLATE_IN
    assert photo_kind_of("PLATE", "OUT") == PHOTO_KIND_PLATE_OUT
    assert photo_kind_of("LOAD", "IN") == PHOTO_KIND_LOAD_IN
    assert photo_kind_of("LOAD", "OUT") == PHOTO_KIND_LOAD_OUT
    assert photo_kind_of("GAUGE", "IN") == ""


def test_build_photo_paths_keeps_one_path_per_slot() -> None:
    paths = build_photo_paths(
        fake_ticket(
            photos=[
                photo(PhotoRole.PLATE, PhotoStage.IN, "po/PLATE_in.jpg"),
                photo(PhotoRole.LOAD, PhotoStage.OUT, "po/LOAD_out.jpg"),
                photo(
                    PhotoRole.DO,
                    PhotoStage.IN,
                    "po/DO_camera.jpg",
                ),
            ]
        )
    )

    assert paths == {
        PHOTO_KIND_PLATE_IN: "po/PLATE_in.jpg",
        PHOTO_KIND_LOAD_OUT: "po/LOAD_out.jpg",
        PHOTO_KIND_DO: "po/DO_camera.jpg",
    }


def test_build_photo_paths_prefers_the_uploaded_surat_jalan() -> None:
    paths = build_photo_paths(
        fake_ticket(
            photos=[
                photo(PhotoRole.DO, PhotoStage.IN, "po/DO_camera.jpg"),
                photo(
                    PhotoRole.DO,
                    PhotoStage.IN,
                    "po/DO_upload.jpg",
                    PhotoSource.UPLOAD,
                ),
            ]
        )
    )

    assert paths[PHOTO_KIND_DO] == "po/DO_upload.jpg"


def test_build_photo_paths_ignores_blank_and_unknown_rows() -> None:
    paths = build_photo_paths(
        fake_ticket(
            photos=[
                photo(PhotoRole.PLATE, PhotoStage.IN, "   "),
                photo(PhotoRole.PLATE, PhotoStage.OUT, ""),
                photo("GAUGE", "IN", "po/x.jpg"),
            ]
        )
    )

    assert paths == {}


# ---------------------------------------------------------------------------
# build_receipt
# ---------------------------------------------------------------------------
def test_build_receipt_formats_the_ticket_for_printing() -> None:
    receipt = build_receipt(
        fake_ticket(is_manual_weight=True, override_by=5),
        datetime(2026, 12, 8, 10, 0),
        company_name="PT Uji Timbang",
    )

    assert receipt.ticket_no == TICKET_NO
    assert receipt.net == "12.250,00 kg"
    assert receipt.variance == "-50,00 kg"
    assert receipt.status_display == "Selesai"
    assert receipt.markers == ("Manual", "Override")
    assert receipt.printed_at == "08/12/2026 10:00"
    assert receipt.company_name == "PT Uji Timbang"
    assert receipt.operator_in == ""
    assert receipt.operator_out == ""


# ---------------------------------------------------------------------------
# recap_group_key
# ---------------------------------------------------------------------------
def test_recap_group_key_by_period_uses_the_local_day() -> None:
    key, label = recap_group_key(row(), GROUP_PERIOD)

    assert key == "2026-12-08"
    assert label == "08/12/2026"


def test_recap_group_key_by_period_accepts_a_naive_timestamp() -> None:
    key, label = recap_group_key(
        row(time_in=datetime(2026, 12, 9, 7, 0)),
        GROUP_PERIOD,
    )

    assert key == "2026-12-09"
    assert label == "09/12/2026"


def test_recap_group_key_without_a_timestamp_is_unknown() -> None:
    assert recap_group_key(row(time_in=None), GROUP_PERIOD) == (
        "",
        "Tanpa keterangan",
    )


def test_recap_group_key_by_material_and_partner() -> None:
    assert recap_group_key(row(), GROUP_MATERIAL) == ("pasir beton", "Pasir Beton")
    assert recap_group_key(row(), GROUP_PARTNER) == (
        "pt sumber makmur",
        "PT Sumber Makmur",
    )


def test_recap_group_key_falls_back_for_a_blank_name() -> None:
    assert recap_group_key(row(material_name=""), GROUP_MATERIAL) == (
        "tanpa keterangan",
        "Tanpa keterangan",
    )


def test_recap_group_key_rejects_an_unknown_grouping() -> None:
    with pytest.raises(ValueError, match="Pengelompokan rekapitulasi"):
        recap_group_key(row(), "driver")


# ---------------------------------------------------------------------------
# build_recap_summary
# ---------------------------------------------------------------------------
def test_build_recap_summary_aggregates_per_material() -> None:
    summary = build_recap_summary(
        [
            row(ticket_id=1),
            row(
                ticket_id=2,
                plate_number="B9999ZZ",
                net_kg=Decimal("10000.00"),
                supplier_weight_kg=Decimal("10000.00"),
                weight_variance_kg=Decimal("0.00"),
                is_zero_net=True,
            ),
            row(
                ticket_id=3,
                material_name="Batu Split",
                net_kg=Decimal("5000.00"),
                supplier_weight_kg=None,
                weight_variance_kg=None,
            ),
        ],
        GROUP_MATERIAL,
        period_label="Periode 01/12/2026 s/d 08/12/2026",
        generated_at=datetime(2026, 12, 8, 10, 0),
    )

    assert summary.is_empty is False
    assert [group.label for group in summary.rows] == [
        "Batu Split",
        "Pasir Beton",
    ]
    pasir = summary.rows[1]
    assert pasir.ticket_count == 2
    assert pasir.net_weight_kg == Decimal("22000.00")
    assert pasir.supplier_weight_kg == Decimal("22050.00")
    assert pasir.variance_kg == Decimal("-50.00")
    assert pasir.zero_net_count == 1
    assert summary.rows[0].supplier_weight_kg == Decimal("0.00")
    assert summary.ticket_count == 3
    assert summary.net_weight_kg == Decimal("27000.00")
    assert summary.zero_net_count == 1
    assert summary.period_label == "Periode 01/12/2026 s/d 08/12/2026"
    assert summary.generated_at == datetime(2026, 12, 8, 10, 0)


def test_build_recap_summary_of_no_rows_is_empty() -> None:
    summary = build_recap_summary([], GROUP_PARTNER, period_label="Semua tiket")

    assert summary.is_empty is True
    assert summary.ticket_count == 0
    assert summary.net_weight_kg == Decimal("0.00")


def test_build_recap_summary_rejects_an_unknown_grouping() -> None:
    with pytest.raises(ValueError, match="Pengelompokan rekapitulasi"):
        build_recap_summary([row()], "driver")

