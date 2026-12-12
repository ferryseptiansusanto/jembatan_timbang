"""Pure Flet 1.x rendering of the two stage weighing screen (Task T3.2.1).

The view only reads :class:`modules.weighing.weighing_state.WeighingState` and
delegates every user event to
:class:`modules.weighing.weighing_coordinator.WeighingCoordinator`
(``.cline/rules/02-architecture-mvvc.md`` and ``03-flet-ui.md``):

* no ``sqlalchemy`` import, no database session, no Bruto/Tara/Netto formula -
  the preview card only shows ``state.preview``,
* no ``update()`` call inside ``__init__`` (the coordinator repaints),
* only Flet >= 1.1.4 APIs (``ft.Button``, ``ft.Colors``, ``ft.Icons``, ...),
* the Surat Jalan photo picker belongs to the coordinator, which owns the
  ``ft.FilePicker`` service: the button only forwards the click.
* Task T3.3.1 adds two modal ``ft.AlertDialog`` windows - the two layer
  tolerance decision (Zero-Net versus Supervisor PIN) and the ``VOID``
  cancellation - both rendered from ``state.close_request`` /
  ``state.void_request`` and wired to the coordinator.
* Task 5.4.2 adds the optional CCTV preview card: every camera role
  (``PLATE``/``LOAD``/``DO``) paints its newest JPEG frame returned by the
  coordinator as a ``data:`` URI, because Flet 1.x has no RTSP/RTMP/MJPEG
  widget (multi camera support from Task J.2).
"""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Final

import flet as ft

from core import theme
from core.shell_state import scale_status_label
from modules.weighing.weighing_state import (
    CAMERA_AUTO_LABEL,
    CAMERA_PREVIEW_LABEL,
    CAMERA_ROLE_EMPTY_TEXT,
    CAMERA_ROLE_LABELS,
    CAMERA_ROLE_ORDER,
    CAMERA_ROLE_UNAVAILABLE_TEXT,
    CAMERA_SECTION_SUBTITLE,
    CAMERA_SECTION_TITLE,
    CHOICE_NONE_LABEL,
    EMPTY_VALUE_DISPLAY,
    FIELD_DO_NUMBER,
    FIELD_DRIVER_NAME,
    FIELD_MATERIAL_ID,
    FIELD_PARTNER_ID,
    FIELD_PLATE_NUMBER,
    FIELD_SUPPLIER_WEIGHT,
    STABILITY_STABLE_TEXT,
    STAGE_IN,
    STAGE_OUT,
    WeighingState,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import
    from modules.weighing.weighing_coordinator import WeighingCoordinator

__all__ = ["WeighingView"]

SCREEN_TITLE: Final = "Transaksi Penimbangan"
SCREEN_SUBTITLE: Final = (
    "Timbang 1 menerbitkan tiket OPEN, Timbang 2 menutupnya menjadi CLOSED. "
    "Tombol simpan hanya aktif saat indikator mengirim berat stabil (ST)."
)
STAGE_SECTION_TITLE: Final = "Tahap Penimbangan"
STAGE_IN_BUTTON: Final = "Timbang 1 (Masuk)"
STAGE_OUT_BUTTON: Final = "Timbang 2 (Keluar)"
FORM_SECTION_TITLE: Final = "Data Kendaraan & Surat Jalan"
FORM_LOCKED_HINT: Final = (
    "Formulir dikunci pada Timbang 2. Pilih tiket OPEN untuk melihat datanya."
)
PHOTO_SECTION_TITLE: Final = "Foto Surat Jalan"
PHOTO_SECTION_SUBTITLE: Final = (
    "Berkas disalin ke penyimpanan terpusat BASE_IMAGE_URL dan database hanya "
    "menyimpan path relatifnya."
)
PICK_PHOTO_LABEL: Final = "Pilih Foto Surat Jalan"
PHOTO_PATH_LABEL: Final = "Path tersimpan: {path}"
SAVE_STAGE_IN_LABEL: Final = "Simpan Timbang 1"
SAVE_STAGE_OUT_LABEL: Final = "Tutup Tiket (Timbang 2)"
SAVING_LABEL: Final = "Menyimpan..."
SAVE_TOOLTIP_STAGE_IN: Final = (
    "Tersedia setelah indikator stabil, plat nomor terisi, dan platform kembali nol."
)
SAVE_TOOLTIP_STAGE_OUT: Final = "Pilih tiket OPEN lalu pastikan berat stabil."
INDICATOR_SECTION_TITLE: Final = "Indikator Timbangan"
INDICATOR_STATUS_LABEL: Final = "Status"
INDICATOR_STABILITY_LABEL: Final = "Stabilitas"
CAMERA_TILE_WIDTH: Final = 152
CAMERA_TILE_IMAGE_HEIGHT: Final = 96
CAMERA_AUTO_TOOLTIP: Final = (
    "Nyalakan untuk memperbarui pratinjau otomatis tiap satu detik."
)
CAMERA_TOOLTIP: Final = (
    "Ambil satu gambar dari setiap kamera tahap aktif. Pratinjau memakai sesi "
    "kamera yang sama dengan snapshot tiket."
)
PREVIEW_SECTION_TITLE: Final = "Pratinjau Perhitungan Timbang 2"
PREVIEW_GROSS_LABEL: Final = "Bruto (berat terbesar)"
PREVIEW_TARE_LABEL: Final = "Tara (berat terkecil)"
PREVIEW_NET_LABEL: Final = "Netto"
PREVIEW_FLOW_LABEL: Final = "Arah Muatan"
PREVIEW_VARIANCE_LABEL: Final = "Selisih Surat Jalan"
LAST_TICKET_LABEL: Final = "Tiket terakhir: {ticket_no}"
QUEUE_SECTION_TITLE: Final = "Antrean Tiket OPEN"
QUEUE_REFRESH_LABEL: Final = "Muat Ulang"
QUEUE_HINT: Final = "Pilih tiket OPEN yang akan ditimbang keluar."
QUEUE_EMPTY_TEXT: Final = (
    "Belum ada tiket OPEN. Simpan Timbang 1 terlebih dahulu."
)
QUEUE_COUNT_TEXT: Final = "{count} tiket menunggu Timbang 2"
QUEUE_TICKET_LABEL: Final = "Tiket OPEN"
VOID_BUTTON_LABEL: Final = "Batalkan Tiket (VOID)"
VOID_BUTTON_TOOLTIP: Final = (
    "Pilih tiket OPEN, lalu isi alasan pembatalan dan PIN Supervisor/Admin."
)
THRESHOLD_CAPTION_LABEL: Final = "Toleransi 2 Lapis"

# --- Two layer tolerance dialog (Task T3.3.1) --------------------------------
CLOSE_DIALOG_TITLE: Final = "Validasi Toleransi Timbang 2"
CLOSE_DIALOG_SUBTITLE: Final = (
    "Netto belum melebihi ambang batas valid sehingga bukan transaksi normal. "
    "Tutup sebagai Batal Muat (Zero-Net) atau minta otorisasi PIN Supervisor."
)
CLOSE_DIALOG_THRESHOLD_LABEL: Final = (
    "Ambang batas valid {threshold} kg (minimal muatan {min_net} kg + margin "
    "error load cell {margin} kg)."
)
CLOSE_DIALOG_HELPER: Final = (
    "Zero-Net menutup tiket dengan Netto 0,00 kg dan tidak dihitung ke tonase. "
    "Otorisasi PIN menyimpan Netto sebenarnya dan dicatat pada Audit Log."
)
CLOSE_DIALOG_PIN_LABEL: Final = "PIN Supervisor / Admin"
CLOSE_DIALOG_PIN_HINT: Final = "Masukkan PIN"
ZERO_NET_LABEL: Final = "Tutup sebagai Batal Muat"
OVERRIDE_LABEL: Final = "Otorisasi PIN"
DIALOG_CANCEL_LABEL: Final = "Batal"
DIALOG_SAVING_LABEL: Final = "Memproses..."

# --- VOID dialog (Task T3.3.1) ----------------------------------------------
VOID_DIALOG_TITLE: Final = "Pembatalan Tiket (VOID)"
VOID_DIALOG_SUBTITLE: Final = (
    "Tiket OPEN akan dibatalkan permanen. Isi alasan pembatalan dan PIN "
    "Supervisor atau Admin; tindakan ini tercatat pada Audit Log."
)
VOID_REASON_LABEL: Final = "Alasan Pembatalan"
VOID_REASON_HINT: Final = "Contoh: salah input nomor polisi"
VOID_DIALOG_SUBMIT_LABEL: Final = "Batalkan Tiket"

TEXT_FIELD_SPECS: Final[dict[str, tuple[str, str, str]]] = {
    FIELD_PLATE_NUMBER: ("Nomor Polisi", "L 1234 AB", "LOCAL_SHIPPING"),
    FIELD_DRIVER_NAME: ("Nama Driver (opsional)", "Budi", "PERSON"),
    FIELD_DO_NUMBER: ("Nomor Surat Jalan / DO", "DO-2026-001", "DESCRIPTION"),
    FIELD_SUPPLIER_WEIGHT: (
        "Berat Surat Jalan (kg, opsional)",
        "12.340,50",
        "SCALE",
    ),
}
NUMERIC_FIELDS: Final[frozenset[str]] = frozenset({FIELD_SUPPLIER_WEIGHT})
DROPDOWN_SPECS: Final[dict[str, str]] = {
    FIELD_PARTNER_ID: "Relasi (Customer / Supplier)",
    FIELD_MATERIAL_ID: "Material / Barang",
}


class WeighingView:
    """Builds the weighing panel: stage switch, form, indicator, and queue."""

    def __init__(
        self,
        state: WeighingState,
        coordinator: WeighingCoordinator,
    ) -> None:
        self.state = state
        self.coordinator = coordinator

        self._stage_buttons: dict[str, ft.Button] = {
            STAGE_IN: ft.Button(
                content=STAGE_IN_BUTTON,
                icon=ft.Icons.RADIO_BUTTON_CHECKED,
                on_click=lambda event: self._handle_stage_click(STAGE_IN),
            ),
            STAGE_OUT: ft.Button(
                content=STAGE_OUT_BUTTON,
                icon=ft.Icons.RADIO_BUTTON_UNCHECKED,
                on_click=lambda event: self._handle_stage_click(STAGE_OUT),
            ),
        }
        self._stage_label_text = ft.Text(
            "",
            size=theme.FONT_SIZE_TITLE,
            weight=ft.FontWeight.W_600,
        )

        self._fields: dict[str, ft.TextField] = {}
        for name, (label, hint, icon_name) in TEXT_FIELD_SPECS.items():
            self._fields[name] = ft.TextField(
                label=label,
                hint_text=hint,
                border=ft.OutlineInputBorder(),
                prefix_icon=getattr(ft.Icons, icon_name),
                keyboard_type=(
                    ft.KeyboardType.NUMBER if name in NUMERIC_FIELDS else None
                ),
                on_change=lambda event, field=name: self._handle_field_change(field),
                expand=True,
            )
        self._dropdowns: dict[str, ft.Dropdown] = {
            name: ft.Dropdown(
                label=label,
                border=ft.OutlineInputBorder(),
                on_select=lambda event, field=name: self._handle_field_change(field),
                expand=True,
            )
            for name, label in DROPDOWN_SPECS.items()
        }

        self._photo_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._photo_path_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )
        self._photo_button = ft.Button(
            content=PICK_PHOTO_LABEL,
            icon=ft.Icons.UPLOAD_FILE,
            on_click=self._handle_photo_click,
        )
        self._form_locked_hint = ft.Text(
            FORM_LOCKED_HINT,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )
        self._form_column = ft.Column(controls=[], spacing=theme.SPACING_SM)

        # --- On screen CCTV preview (Task 5.4.2 + Task J.2) ---
        # One tile per camera role (PLATE/LOAD/DO): Flet 1.x cannot play
        # RTSP/RTMP, so every role paints its newest JPEG frame as a data URI.
        self._camera_images: dict[str, ft.Image] = {}
        self._camera_placeholders: dict[str, ft.Text] = {}
        self._camera_summary_texts: dict[str, ft.Text] = {}
        self._camera_tiles: dict[str, ft.Container] = {}
        for role in CAMERA_ROLE_ORDER:
            self._build_camera_tile(role)
        self._camera_button = ft.Button(
            content=CAMERA_PREVIEW_LABEL,
            icon=ft.Icons.PHOTO_CAMERA,
            tooltip=CAMERA_TOOLTIP,
            on_click=self._handle_camera_refresh,
        )
        self._camera_auto_switch = ft.Switch(
            label=CAMERA_AUTO_LABEL,
            value=False,
            tooltip=CAMERA_AUTO_TOOLTIP,
            on_change=self._handle_camera_auto,
        )
        self._camera_row = ft.Row(
            controls=[self._camera_tiles[role] for role in CAMERA_ROLE_ORDER],
            spacing=theme.SPACING_SM,
            run_spacing=theme.SPACING_SM,
            wrap=True,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )
        self._camera_card: ft.Control | None = None
        self._camera_src_cache: dict[str, tuple[bytes, str]] = {}

        self._weight_text = ft.Text(
            "",
            size=theme.FONT_SIZE_DISPLAY,
            weight=ft.FontWeight.BOLD,
            color=theme.BRAND_SEED_COLOR,
        )
        self._weight_unit_text = ft.Text(
            "kg",
            size=theme.FONT_SIZE_TITLE,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._status_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            weight=ft.FontWeight.W_600,
        )
        self._stability_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._zero_hint_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.WARNING_COLOR,
            visible=False,
        )

        self._gross_value = self._build_value_text(theme.INFO_COLOR)
        self._tare_value = self._build_value_text(theme.MUTED_TEXT_COLOR)
        self._net_value = self._build_value_text(theme.BRAND_SEED_COLOR)
        self._flow_value = self._build_value_text(theme.SUCCESS_COLOR)
        self._variance_value = self._build_value_text(theme.WARNING_COLOR)
        self._variance_note = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._tare_warning_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.WARNING_COLOR,
            visible=False,
        )
        self._last_ticket_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.SUCCESS_COLOR,
            visible=False,
        )

        self._ticket_dropdown = ft.Dropdown(
            label=QUEUE_TICKET_LABEL,
            border=ft.OutlineInputBorder(),
            on_select=self._handle_ticket_select,
            expand=True,
        )
        self._ticket_detail_text = ft.Text(
            QUEUE_HINT,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._queue_count_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._queue_button = ft.Button(
            content=QUEUE_REFRESH_LABEL,
            icon=ft.Icons.REFRESH,
            on_click=self._handle_queue_reload,
        )
        self._void_button = ft.Button(
            content=VOID_BUTTON_LABEL,
            icon=ft.Icons.CANCEL,
            tooltip=VOID_BUTTON_TOOLTIP,
            on_click=self._handle_void_click,
        )
        self._threshold_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )

        self._save_button = ft.Button(
            content=SAVE_STAGE_IN_LABEL,
            icon=ft.Icons.SAVE,
            height=52,
            on_click=self._handle_save,
        )
        self._progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )
        self._error_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._success_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.SUCCESS_COLOR,
            visible=False,
        )
        # Soft feedback of the optional hardware plugins (Task T4.1.1): a dead
        # camera never turns into a red error that looks like a failed ticket.
        self._plugin_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.WARNING_COLOR,
            visible=False,
        )

        # --- Zero-Net / Supervisor PIN dialog (Task T3.3.1) ---
        self._close_dialog_detail = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            weight=ft.FontWeight.W_600,
        )
        self._close_dialog_threshold = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._close_pin_field = ft.TextField(
            label=CLOSE_DIALOG_PIN_LABEL,
            hint_text=CLOSE_DIALOG_PIN_HINT,
            password=True,
            can_reveal_password=True,
            keyboard_type=ft.KeyboardType.NUMBER,
            border=ft.OutlineInputBorder(),
            on_change=self._handle_close_pin_change,
            on_submit=self._handle_override_click,
        )
        self._close_dialog_error = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._zero_net_button = ft.Button(
            content=ZERO_NET_LABEL,
            icon=ft.Icons.REMOVE_CIRCLE_OUTLINE,
            on_click=self._handle_zero_net_click,
        )
        self._close_cancel_button = ft.Button(
            content=DIALOG_CANCEL_LABEL,
            on_click=self._handle_close_cancel,
        )
        self._override_button = ft.Button(
            content=OVERRIDE_LABEL,
            icon=ft.Icons.VERIFIED_USER,
            on_click=self._handle_override_click,
        )
        self._close_dialog: ft.AlertDialog | None = None

        # --- VOID reason + PIN dialog (Task T3.3.1) ---
        self._void_dialog_detail = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            weight=ft.FontWeight.W_600,
        )
        self._void_reason_field = ft.TextField(
            label=VOID_REASON_LABEL,
            hint_text=VOID_REASON_HINT,
            multiline=True,
            min_lines=2,
            max_lines=4,
            border=ft.OutlineInputBorder(),
            on_change=self._handle_void_reason_change,
        )
        self._void_pin_field = ft.TextField(
            label=CLOSE_DIALOG_PIN_LABEL,
            hint_text=CLOSE_DIALOG_PIN_HINT,
            password=True,
            can_reveal_password=True,
            keyboard_type=ft.KeyboardType.NUMBER,
            border=ft.OutlineInputBorder(),
            on_change=self._handle_void_pin_change,
            on_submit=self._handle_void_submit,
        )
        self._void_dialog_error = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._void_cancel_button = ft.Button(
            content=DIALOG_CANCEL_LABEL,
            on_click=self._handle_void_cancel,
        )
        self._void_submit_button = ft.Button(
            content=VOID_DIALOG_SUBMIT_LABEL,
            icon=ft.Icons.CANCEL,
            on_click=self._handle_void_submit,
        )
        self._void_dialog: ft.AlertDialog | None = None
        self._root: ft.Control | None = None

    # ------------------------------------------------------------------
    # Controls exposed for the coordinator and the tests
    # ------------------------------------------------------------------
    @staticmethod
    def _build_value_text(color: str) -> ft.Text:
        """Build one right aligned value label of the preview card."""
        return ft.Text(
            EMPTY_VALUE_DISPLAY,
            size=theme.FONT_SIZE_TITLE,
            weight=ft.FontWeight.W_600,
            color=color,
            text_align=ft.TextAlign.RIGHT,
            expand=True,
        )

    @property
    def root(self) -> ft.Control | None:
        """The control returned by the last :meth:`build_panel` call."""
        return self._root

    @property
    def stage_label_text(self) -> ft.Text:
        """The caption describing the active weighing stage."""
        return self._stage_label_text

    def stage_button(self, stage: str) -> ft.Button:
        """Return the stage switch button of ``STAGE_IN`` or ``STAGE_OUT``."""
        return self._stage_buttons[stage]

    def field(self, name: str) -> ft.TextField:
        """Return the text field registered under ``FIELD_*`` name."""
        return self._fields[name]

    def dropdown(self, name: str) -> ft.Dropdown:
        """Return the dropdown registered under ``FIELD_*`` name."""
        return self._dropdowns[name]

    def field_value(self, name: str) -> str:
        """Read the raw widget value so tests and the coordinator can reuse it."""
        if name in self._fields:
            return self._fields[name].value or ""
        dropdown = self._dropdowns[name]
        return dropdown.value or ""

    @property
    def form_column(self) -> ft.Column:
        """The column owning the vehicle and Surat Jalan inputs."""
        return self._form_column

    @property
    def form_locked_hint(self) -> ft.Text:
        """Caption shown while the form is locked on Timbang 2."""
        return self._form_locked_hint

    @property
    def photo_button(self) -> ft.Button:
        """The ``Pilih Foto Surat Jalan`` button."""
        return self._photo_button

    @property
    def photo_text(self) -> ft.Text:
        """Caption of the stored Surat Jalan photo."""
        return self._photo_text

    @property
    def photo_path_text(self) -> ft.Text:
        """Caption showing the relative path saved in the database."""
        return self._photo_path_text

    @property
    def camera_card(self) -> ft.Control | None:
        """The CCTV preview card built by the last :meth:`build_panel` call."""
        return self._camera_card

    @property
    def camera_tiles(self) -> dict[str, ft.Container]:
        """Preview tile per camera role (``PLATE``/``LOAD``/``DO``)."""
        return self._camera_tiles

    @property
    def camera_images(self) -> dict[str, ft.Image]:
        """The picture painting the newest preview frame of each role."""
        return self._camera_images

    @property
    def camera_placeholders(self) -> dict[str, ft.Text]:
        """Caption shown per role until its first preview frame arrives."""
        return self._camera_placeholders

    @property
    def camera_summary_texts(self) -> dict[str, ft.Text]:
        """One line status of each role (clock, soft error, or placeholder)."""
        return self._camera_summary_texts

    @property
    def camera_row(self) -> ft.Row:
        """The wrapping row holding every camera role tile."""
        return self._camera_row

    @property
    def camera_button(self) -> ft.Button:
        """The ``Ambil Gambar`` button of the preview card."""
        return self._camera_button

    @property
    def camera_auto_switch(self) -> ft.Switch:
        """The ``Auto (1 detik)`` switch of the preview card."""
        return self._camera_auto_switch

    @property
    def weight_text(self) -> ft.Text:
        """The large live indicator weight."""
        return self._weight_text

    @property
    def status_text(self) -> ft.Text:
        """The scale connection status label."""
        return self._status_text

    @property
    def stability_text(self) -> ft.Text:
        """The stability caption of the last reading."""
        return self._stability_text

    @property
    def zero_hint_text(self) -> ft.Text:
        """The ``platform must return to zero`` warning."""
        return self._zero_hint_text

    @property
    def gross_value(self) -> ft.Text:
        """The Bruto preview value."""
        return self._gross_value

    @property
    def tare_value(self) -> ft.Text:
        """The Tara preview value."""
        return self._tare_value

    @property
    def net_value(self) -> ft.Text:
        """The Netto preview value."""
        return self._net_value

    @property
    def flow_value(self) -> ft.Text:
        """The flow direction preview value."""
        return self._flow_value

    @property
    def variance_value(self) -> ft.Text:
        """The Surat Jalan variance preview value."""
        return self._variance_value

    @property
    def variance_note(self) -> ft.Text:
        """The explanatory caption below the variance value."""
        return self._variance_note

    @property
    def tare_warning_text(self) -> ft.Text:
        """The yellow soft warning about an unusual empty weight."""
        return self._tare_warning_text

    @property
    def last_ticket_text(self) -> ft.Text:
        """The ``tiket terakhir`` caption of the previous transaction."""
        return self._last_ticket_text

    @property
    def ticket_dropdown(self) -> ft.Dropdown:
        """The OPEN ticket selector used by Timbang 2."""
        return self._ticket_dropdown

    @property
    def ticket_detail_text(self) -> ft.Text:
        """The detail caption of the selected OPEN ticket."""
        return self._ticket_detail_text

    @property
    def queue_count_text(self) -> ft.Text:
        """The caption counting the pending OPEN tickets."""
        return self._queue_count_text

    @property
    def queue_button(self) -> ft.Button:
        """The ``Muat Ulang`` queue button."""
        return self._queue_button

    @property
    def save_button(self) -> ft.Button:
        """The primary save button of the active stage."""
        return self._save_button

    @property
    def progress(self) -> ft.ProgressRing:
        """The small spinner shown while a ticket is saved."""
        return self._progress

    @property
    def error_text(self) -> ft.Text:
        """The red error message below the header."""
        return self._error_text

    @property
    def success_text(self) -> ft.Text:
        """The green success message below the header."""
        return self._success_text

    @property
    def void_button(self) -> ft.Button:
        """The ``Batalkan Tiket (VOID)`` button of the weighing panel."""
        return self._void_button

    @property
    def threshold_text(self) -> ft.Text:
        """The caption describing the two layer tolerance of Timbang 2."""
        return self._threshold_text

    @property
    def close_dialog(self) -> ft.AlertDialog | None:
        """The dialog returned by the last :meth:`build_close_dialog` call."""
        return self._close_dialog

    @property
    def close_dialog_detail(self) -> ft.Text:
        """The ticket identification line of the tolerance dialog."""
        return self._close_dialog_detail

    @property
    def close_dialog_threshold(self) -> ft.Text:
        """The caption describing the two tolerance layers of the dialog."""
        return self._close_dialog_threshold

    @property
    def close_dialog_error(self) -> ft.Text:
        """The inline red message of the tolerance dialog."""
        return self._close_dialog_error

    @property
    def close_pin_field(self) -> ft.TextField:
        """The Supervisor PIN entry of the tolerance dialog."""
        return self._close_pin_field

    @property
    def zero_net_button(self) -> ft.Button:
        """The ``Tutup sebagai Batal Muat`` (Zero-Net) button."""
        return self._zero_net_button

    @property
    def override_button(self) -> ft.Button:
        """The ``Otorisasi PIN`` button of the tolerance dialog."""
        return self._override_button

    @property
    def close_cancel_button(self) -> ft.Button:
        """The ``Batal`` button of the tolerance dialog."""
        return self._close_cancel_button

    @property
    def void_dialog(self) -> ft.AlertDialog | None:
        """The dialog returned by the last :meth:`build_void_dialog` call."""
        return self._void_dialog

    @property
    def void_dialog_detail(self) -> ft.Text:
        """The ticket identification line of the ``VOID`` dialog."""
        return self._void_dialog_detail

    @property
    def void_reason_field(self) -> ft.TextField:
        """The cancellation reason entry of the ``VOID`` dialog."""
        return self._void_reason_field

    @property
    def void_pin_field(self) -> ft.TextField:
        """The Supervisor PIN entry of the ``VOID`` dialog."""
        return self._void_pin_field

    @property
    def void_dialog_error(self) -> ft.Text:
        """The inline red message of the ``VOID`` dialog."""
        return self._void_dialog_error

    @property
    def void_submit_button(self) -> ft.Button:
        """The ``Batalkan Tiket`` submit button of the ``VOID`` dialog."""
        return self._void_submit_button

    @property
    def void_cancel_button(self) -> ft.Button:
        """The ``Batal`` button of the ``VOID`` dialog."""
        return self._void_cancel_button

    # ------------------------------------------------------------------
    # Event handlers - every one of them delegates to the coordinator
    # ------------------------------------------------------------------
    def _handle_stage_click(self, stage: str) -> None:
        self.coordinator.switch_stage(stage)

    def _handle_field_change(self, name: str) -> None:
        self.coordinator.update_field(name, self.field_value(name))

    def _handle_ticket_select(self, event: ft.Event[ft.Dropdown]) -> None:
        self.coordinator.select_ticket(self._ticket_dropdown.value or "")

    def _handle_queue_reload(self, event: ft.Event[ft.Button]) -> None:
        self.coordinator.reload_open_tickets()

    def _handle_photo_click(self, event: ft.Event[ft.Button]) -> None:
        self.coordinator.pick_photo()

    def _handle_camera_refresh(self, event: ft.Event[ft.Button]) -> None:
        self.coordinator.refresh_camera_preview()

    def _handle_camera_auto(self, event: object | None = None) -> None:
        self.coordinator.set_camera_auto(bool(self._camera_auto_switch.value))

    def _handle_save(self, event: ft.Event[ft.Button]) -> None:
        self.coordinator.save()

    def _handle_void_click(self, event: ft.Event[ft.Button]) -> None:
        self.coordinator.open_void_dialog()

    def _handle_zero_net_click(self, event: ft.Event[ft.Button]) -> None:
        self.coordinator.close_as_zero_net()

    def _handle_override_click(self, event: object | None = None) -> None:
        self.coordinator.submit_override()

    def _handle_close_cancel(self, event: object | None = None) -> None:
        self.coordinator.cancel_close_decision()

    def _handle_close_pin_change(self, event: object | None = None) -> None:
        self.coordinator.update_pin(self._close_pin_field.value)

    def _handle_void_reason_change(self, event: object | None = None) -> None:
        self.coordinator.update_void_reason(self._void_reason_field.value)

    def _handle_void_pin_change(self, event: object | None = None) -> None:
        self.coordinator.update_pin(self._void_pin_field.value)

    def _handle_void_submit(self, event: object | None = None) -> None:
        self.coordinator.submit_void()

    def _handle_void_cancel(self, event: object | None = None) -> None:
        self.coordinator.cancel_void()

    # ------------------------------------------------------------------
    # Panel builder
    # ------------------------------------------------------------------
    def build_panel(self) -> ft.Control:
        """Build the whole weighing screen from the current state."""
        self._form_column.controls = [
            ft.Row(
                controls=[
                    self._fields[FIELD_PLATE_NUMBER],
                    self._fields[FIELD_DRIVER_NAME],
                ],
                spacing=theme.SPACING_MD,
            ),
            ft.Row(
                controls=[
                    self._fields[FIELD_DO_NUMBER],
                    self._fields[FIELD_SUPPLIER_WEIGHT],
                ],
                spacing=theme.SPACING_MD,
            ),
            ft.Row(
                controls=[
                    self._dropdowns[FIELD_PARTNER_ID],
                    self._dropdowns[FIELD_MATERIAL_ID],
                ],
                spacing=theme.SPACING_MD,
            ),
            self._form_locked_hint,
        ]

        self._root = ft.Container(
            expand=True,
            bgcolor=theme.APP_BACKGROUND_COLOR,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    self._build_header(),
                    self._error_text,
                    self._success_text,
                    self._plugin_text,
                    self._build_stage_card(),
                    ft.Row(
                        controls=[
                            ft.Column(
                                controls=[
                                    self._build_form_card(),
                                    self._build_photo_card(),
                                    self._build_action_row(),
                                ],
                                spacing=theme.SPACING_MD,
                                expand=3,
                            ),
                            ft.Column(
                                controls=[
                                    self._build_indicator_card(),
                                    self._build_camera_card(),
                                    self._build_preview_card(),
                                    self._build_queue_card(),
                                ],
                                spacing=theme.SPACING_MD,
                                expand=2,
                            ),
                        ],
                        spacing=theme.SPACING_MD,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                ],
                spacing=theme.SPACING_MD,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
        )
        self.refresh()
        return self._root

    def refresh(self) -> None:
        """Copy every state value into the already built controls.

        Never calls ``update()``: the coordinator owns the repaint so the view
        stays a pure renderer (``.cline/rules/03-flet-ui.md``).
        """
        state = self.state
        self._refresh_stage(state)
        self._refresh_form(state)
        self._refresh_photo(state)
        self._refresh_camera(state)
        self._refresh_indicator(state)
        self._refresh_preview(state)
        self._refresh_queue(state)

        self._save_button.content = (
            SAVE_STAGE_OUT_LABEL if state.is_stage_out else SAVE_STAGE_IN_LABEL
        )
        self._save_button.icon = (
            ft.Icons.LOCK if state.is_stage_out else ft.Icons.SAVE
        )
        self._save_button.disabled = not (
            state.can_close if state.is_stage_out else state.can_start
        )
        self._save_button.tooltip = (
            SAVE_TOOLTIP_STAGE_OUT if state.is_stage_out else SAVE_TOOLTIP_STAGE_IN
        )

        self._progress.visible = state.is_busy
        self._error_text.value = state.error_message
        self._error_text.visible = bool(state.error_message)
        self._success_text.value = state.success_message
        self._success_text.visible = bool(state.success_message)
        self._plugin_text.value = state.plugin_notice
        self._plugin_text.visible = bool(state.plugin_notice)

        self._void_button.disabled = not state.can_void_selected
        self._threshold_text.value = (
            f"{THRESHOLD_CAPTION_LABEL}: {state.threshold_hint}"
            if state.threshold_hint
            else ""
        )
        self._threshold_text.visible = bool(state.threshold_hint)

    # ------------------------------------------------------------------
    # State to control binding
    # ------------------------------------------------------------------
    def _refresh_stage(self, state: WeighingState) -> None:
        self._stage_label_text.value = state.stage_label
        for stage, button in self._stage_buttons.items():
            is_active = stage == state.stage
            button.icon = (
                ft.Icons.RADIO_BUTTON_CHECKED
                if is_active
                else ft.Icons.RADIO_BUTTON_UNCHECKED
            )
            button.bgcolor = (
                theme.HIGHLIGHT_BACKGROUND_COLOR
                if is_active
                else theme.SURFACE_BACKGROUND_COLOR
            )
            button.disabled = state.is_busy

    def _refresh_form(self, state: WeighingState) -> None:
        locked = state.is_busy or state.is_stage_out
        values = {
            FIELD_PLATE_NUMBER: state.plate_number,
            FIELD_DRIVER_NAME: state.driver_name,
            FIELD_DO_NUMBER: state.do_number,
            FIELD_SUPPLIER_WEIGHT: state.supplier_weight_text,
        }
        for name, text_field in self._fields.items():
            text_field.value = values.get(name, "")
            text_field.disabled = locked
        self._fill_dropdown(
            self._dropdowns[FIELD_PARTNER_ID],
            state.partner_options,
            state.partner_id,
            locked,
        )
        self._fill_dropdown(
            self._dropdowns[FIELD_MATERIAL_ID],
            state.material_options,
            state.material_id,
            locked,
        )
        self._form_locked_hint.visible = state.is_stage_out

    def _fill_dropdown(
        self,
        dropdown: ft.Dropdown,
        options: list,
        current_id: int | None,
        locked: bool,
    ) -> None:
        signature = tuple((option.value, option.label) for option in options)
        if dropdown.data != signature:
            dropdown.options = [
                ft.DropdownOption(key="", text=CHOICE_NONE_LABEL),
                *[
                    ft.DropdownOption(key=str(option.value), text=option.label)
                    for option in options
                ],
            ]
            dropdown.data = signature
        dropdown.value = "" if current_id is None else str(current_id)
        dropdown.disabled = locked

    def _refresh_photo(self, state: WeighingState) -> None:
        self._photo_text.value = state.photo_display
        self._photo_text.color = (
            theme.SUCCESS_COLOR if state.has_photo else theme.MUTED_TEXT_COLOR
        )
        self._photo_path_text.value = PHOTO_PATH_LABEL.format(path=state.photo_path)
        self._photo_path_text.visible = state.has_photo
        self._photo_button.disabled = state.is_busy or state.is_stage_out

    def _refresh_camera(self, state: WeighingState) -> None:
        """Bind the preview state of every camera role to its tile."""
        if self._camera_card is not None:
            self._camera_card.visible = state.camera_available
        for role in CAMERA_ROLE_ORDER:
            visible = state.camera_available and state.is_camera_role_visible(role)
            self._camera_tiles[role].visible = visible
            payload = state.camera_frame_for(role)
            image = self._camera_images[role]
            source = self._camera_source(role, payload)
            if image.src != source:
                image.src = source
            image.visible = bool(payload)
            self._camera_placeholders[role].visible = not payload
            self._camera_placeholders[role].value = (
                CAMERA_ROLE_EMPTY_TEXT
                if visible
                else CAMERA_ROLE_UNAVAILABLE_TEXT
            )
            status = state.camera_summary_for(role)
            summary_text = self._camera_summary_texts[role]
            summary_text.value = status
            summary_text.color = (
                theme.WARNING_COLOR
                if state.camera_error_for(role)
                else theme.MUTED_TEXT_COLOR
            )
            summary_text.visible = bool(status)
        self._camera_auto_switch.value = state.camera_auto
        self._camera_auto_switch.disabled = not state.camera_available
        self._camera_button.disabled = (
            state.is_busy
            or state.camera_busy
            or not state.camera_available
            or not state.camera_roles
        )

    def _camera_source(self, role: str, payload: bytes) -> str:
        """Return the ``data:`` URI of ``payload``, encoded once per frame."""
        if not payload:
            self._camera_src_cache.pop(role, None)
            return ""
        cached_frame, cached_source = self._camera_src_cache.get(role, (b"", ""))
        if cached_frame == payload:
            return cached_source
        encoded = base64.b64encode(payload).decode("ascii")
        source = f"data:{self._guess_image_mime(payload)};base64,{encoded}"
        self._camera_src_cache[role] = (payload, source)
        return source

    @staticmethod
    def _guess_image_mime(payload: bytes) -> str:
        """Guess the mime type of a camera frame from its magic bytes."""
        if payload.startswith(b"\x89PNG"):
            return "image/png"
        if payload.startswith(b"BM"):
            return "image/bmp"
        if payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
            return "image/webp"
        return "image/jpeg"

    def _refresh_indicator(self, state: WeighingState) -> None:
        self._weight_text.value = state.weight_display
        self._weight_text.color = (
            theme.BRAND_SEED_COLOR if state.is_connected else theme.MUTED_TEXT_COLOR
        )
        status_label = scale_status_label(state.scale_status)
        self._status_text.value = f"{INDICATOR_STATUS_LABEL}: {status_label}"
        self._status_text.color = (
            theme.SUCCESS_COLOR if state.is_connected else theme.DANGER_COLOR
        )
        self._stability_text.value = (
            f"{INDICATOR_STABILITY_LABEL}: {state.stability_display}"
        )
        self._stability_text.color = (
            theme.SUCCESS_COLOR
            if state.stability_display == STABILITY_STABLE_TEXT
            else theme.MUTED_TEXT_COLOR
        )
        self._zero_hint_text.value = state.zero_band_hint
        self._zero_hint_text.visible = bool(state.zero_band_hint)

    def _refresh_preview(self, state: WeighingState) -> None:
        preview = state.preview
        self._gross_value.value = (
            preview.gross_display if preview else EMPTY_VALUE_DISPLAY
        )
        self._tare_value.value = (
            preview.tare_display if preview else EMPTY_VALUE_DISPLAY
        )
        self._net_value.value = preview.net_display if preview else EMPTY_VALUE_DISPLAY
        self._flow_value.value = (
            preview.flow_display if preview else EMPTY_VALUE_DISPLAY
        )
        self._variance_value.value = (
            preview.variance_display if preview else EMPTY_VALUE_DISPLAY
        )
        self._variance_note.value = preview.variance_note if preview else ""
        self._tare_warning_text.value = state.tare_warning
        self._tare_warning_text.visible = bool(state.tare_warning)
        self._last_ticket_text.value = LAST_TICKET_LABEL.format(
            ticket_no=state.last_ticket_no
        )
        self._last_ticket_text.visible = bool(state.last_ticket_no)

    def _refresh_queue(self, state: WeighingState) -> None:
        rows = state.open_tickets
        signature = tuple(rows)
        if self._ticket_dropdown.data != signature:
            self._ticket_dropdown.options = [
                ft.DropdownOption(key=str(row.ticket_id), text=row.label)
                for row in rows
            ]
            self._ticket_dropdown.data = signature
        self._ticket_dropdown.value = (
            None if state.selected_ticket_id is None else str(state.selected_ticket_id)
        )
        self._ticket_dropdown.disabled = state.is_busy or not rows

        selected = state.selected_ticket
        if selected is not None:
            self._ticket_detail_text.value = selected.detail
        else:
            self._ticket_detail_text.value = QUEUE_HINT if rows else QUEUE_EMPTY_TEXT
        self._queue_count_text.value = QUEUE_COUNT_TEXT.format(
            count=state.open_ticket_count
        )
        self._queue_button.disabled = state.is_busy

    # ------------------------------------------------------------------
    # Section builders
    # ------------------------------------------------------------------
    def _build_card(
        self,
        title: str,
        controls: list[ft.Control],
        subtitle: str = "",
    ) -> ft.Control:
        content: list[ft.Control] = [
            ft.Text(
                title,
                size=theme.FONT_SIZE_TITLE,
                weight=ft.FontWeight.W_600,
            )
        ]
        if subtitle:
            content.append(
                ft.Text(
                    subtitle,
                    size=theme.FONT_SIZE_CAPTION,
                    color=theme.MUTED_TEXT_COLOR,
                )
            )
        content.extend(controls)
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(controls=content, spacing=theme.SPACING_SM),
        )

    def _build_header(self) -> ft.Control:
        return ft.Row(
            controls=[
                ft.Column(
                    controls=[
                        ft.Text(
                            SCREEN_TITLE,
                            size=theme.FONT_SIZE_HEADLINE,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.Text(
                            SCREEN_SUBTITLE,
                            size=theme.FONT_SIZE_BODY,
                            color=theme.MUTED_TEXT_COLOR,
                        ),
                    ],
                    spacing=theme.SPACING_XS,
                    expand=True,
                ),
                ft.Row(
                    controls=[self._progress],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _build_stage_card(self) -> ft.Control:
        return self._build_card(
            STAGE_SECTION_TITLE,
            [
                ft.Row(
                    controls=[
                        self._stage_buttons[STAGE_IN],
                        self._stage_buttons[STAGE_OUT],
                        self._stage_label_text,
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                )
            ],
        )

    def _build_form_card(self) -> ft.Control:
        return self._build_card(FORM_SECTION_TITLE, [self._form_column])

    def _build_photo_card(self) -> ft.Control:
        return self._build_card(
            PHOTO_SECTION_TITLE,
            [
                ft.Row(
                    controls=[
                        ft.Icon(
                            ft.Icons.IMAGE,
                            size=20,
                            color=theme.MUTED_TEXT_COLOR,
                        ),
                        self._photo_text,
                    ],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self._photo_path_text,
                ft.Row(
                    controls=[self._photo_button],
                    spacing=theme.SPACING_SM,
                ),
            ],
            subtitle=PHOTO_SECTION_SUBTITLE,
        )

    def _build_action_row(self) -> ft.Control:
        return ft.Row(
            controls=[self._save_button, self._void_button, self._tare_warning_text],
            spacing=theme.SPACING_MD,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _build_indicator_card(self) -> ft.Control:
        return self._build_card(
            INDICATOR_SECTION_TITLE,
            [
                ft.Row(
                    controls=[self._weight_text, self._weight_unit_text],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                ),
                ft.Row(
                    controls=[
                        ft.Icon(
                            ft.Icons.SENSORS,
                            size=18,
                            color=theme.MUTED_TEXT_COLOR,
                        ),
                        self._status_text,
                        self._stability_text,
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self._zero_hint_text,
                self._last_ticket_text,
            ],
        )

    def _build_camera_tile(self, role: str) -> None:
        """Create the preview widgets of one camera role."""
        image = ft.Image(
            src=b"",
            # ``gapless_playback`` is the Flutter side frame buffer: the last
            # decoded frame stays painted while the next data URI decodes, so
            # the one second preview loop never flashes an empty tile.
            gapless_playback=True,
            fit=ft.BoxFit.CONTAIN,
            height=CAMERA_TILE_IMAGE_HEIGHT,
            border_radius=theme.RADIUS_SM,
            visible=False,
        )
        placeholder = ft.Text(
            CAMERA_ROLE_EMPTY_TEXT,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            text_align=ft.TextAlign.CENTER,
        )
        status = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )
        self._camera_images[role] = image
        self._camera_placeholders[role] = placeholder
        self._camera_summary_texts[role] = status
        self._camera_tiles[role] = ft.Container(
            width=CAMERA_TILE_WIDTH,
            padding=ft.Padding.all(theme.SPACING_SM),
            bgcolor=theme.MUTED_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_SM,
            visible=False,
            content=ft.Column(
                controls=[
                    ft.Text(
                        CAMERA_ROLE_LABELS.get(role, role),
                        size=theme.FONT_SIZE_CAPTION,
                        weight=ft.FontWeight.W_600,
                    ),
                    ft.Container(
                        height=CAMERA_TILE_IMAGE_HEIGHT,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Column(
                            controls=[image, placeholder],
                            spacing=theme.SPACING_XS,
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    ),
                    status,
                ],
                spacing=theme.SPACING_XS,
            ),
        )

    def _build_camera_card(self) -> ft.Control:
        """Build the optional CCTV preview card of the active stage cameras."""
        self._camera_card = self._build_card(
            CAMERA_SECTION_TITLE,
            [
                self._camera_row,
                ft.Row(
                    controls=[self._camera_button, self._camera_auto_switch],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            subtitle=CAMERA_SECTION_SUBTITLE,
        )
        self._camera_card.visible = self.state.camera_available
        return self._camera_card

    def _build_preview_card(self) -> ft.Control:
        return self._build_card(
            PREVIEW_SECTION_TITLE,
            [
                self._build_preview_row(PREVIEW_GROSS_LABEL, self._gross_value),
                self._build_preview_row(PREVIEW_TARE_LABEL, self._tare_value),
                self._build_preview_row(PREVIEW_NET_LABEL, self._net_value),
                self._build_preview_row(PREVIEW_FLOW_LABEL, self._flow_value),
                self._build_preview_row(
                    PREVIEW_VARIANCE_LABEL,
                    self._variance_value,
                ),
                self._variance_note,
                self._threshold_text,
            ],
        )

    def _build_preview_row(self, label: str, value_control: ft.Text) -> ft.Control:
        return ft.Row(
            controls=[
                ft.Text(
                    label,
                    size=theme.FONT_SIZE_BODY,
                    color=theme.MUTED_TEXT_COLOR,
                ),
                value_control,
            ],
            spacing=theme.SPACING_SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _build_queue_card(self) -> ft.Control:
        return self._build_card(
            QUEUE_SECTION_TITLE,
            [
                ft.Row(
                    controls=[self._ticket_dropdown, self._queue_button],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self._ticket_detail_text,
                self._queue_count_text,
            ],
        )

    # ------------------------------------------------------------------
    # Zero-Net / Supervisor PIN dialog (Task T3.3.1)
    # ------------------------------------------------------------------
    def build_close_dialog(self) -> ft.AlertDialog:
        """Build the two layer tolerance decision dialog."""
        self._close_dialog = ft.AlertDialog(
            modal=True,
            title=CLOSE_DIALOG_TITLE,
            content=ft.Column(
                controls=[
                    ft.Text(
                        CLOSE_DIALOG_SUBTITLE,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    self._close_dialog_detail,
                    self._close_dialog_threshold,
                    ft.Text(
                        CLOSE_DIALOG_HELPER,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    self._close_pin_field,
                    self._close_dialog_error,
                ],
                spacing=theme.SPACING_SM,
                tight=True,
                width=460,
            ),
            actions=[
                self._zero_net_button,
                self._close_cancel_button,
                self._override_button,
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.refresh_close_dialog()
        return self._close_dialog

    def refresh_close_dialog(self) -> None:
        """Repaint the tolerance dialog from the current state."""
        state = self.state
        request = state.close_request
        self._close_dialog_detail.value = request.detail if request else ""
        self._close_dialog_detail.visible = request is not None
        self._close_dialog_threshold.value = (
            CLOSE_DIALOG_THRESHOLD_LABEL.format(
                threshold=request.threshold.threshold_display,
                min_net=request.threshold.min_net_display,
                margin=request.threshold.margin_display,
            )
            if request
            else ""
        )
        self._close_dialog_threshold.visible = request is not None
        self._close_pin_field.value = state.pin_input
        self._close_pin_field.disabled = state.is_busy
        self._zero_net_button.disabled = state.is_busy
        self._override_button.disabled = state.is_busy
        self._close_cancel_button.disabled = state.is_busy
        self._close_dialog_error.value = state.dialog_error
        self._close_dialog_error.visible = bool(state.dialog_error)

    # ------------------------------------------------------------------
    # VOID dialog (Task T3.3.1)
    # ------------------------------------------------------------------
    def build_void_dialog(self) -> ft.AlertDialog:
        """Build the ``VOID`` reason + Supervisor PIN dialog."""
        self._void_dialog = ft.AlertDialog(
            modal=True,
            title=VOID_DIALOG_TITLE,
            content=ft.Column(
                controls=[
                    ft.Text(
                        VOID_DIALOG_SUBTITLE,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    self._void_dialog_detail,
                    self._void_reason_field,
                    self._void_pin_field,
                    self._void_dialog_error,
                ],
                spacing=theme.SPACING_SM,
                tight=True,
                width=460,
            ),
            actions=[
                self._void_cancel_button,
                self._void_submit_button,
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.refresh_void_dialog()
        return self._void_dialog

    def refresh_void_dialog(self) -> None:
        """Repaint the ``VOID`` dialog from the current state."""
        state = self.state
        request = state.void_request
        self._void_dialog_detail.value = request.detail if request else ""
        self._void_dialog_detail.visible = request is not None
        self._void_reason_field.value = state.void_reason
        self._void_reason_field.disabled = state.is_busy
        self._void_pin_field.value = state.pin_input
        self._void_pin_field.disabled = state.is_busy
        self._void_submit_button.disabled = state.is_busy
        self._void_submit_button.content = (
            DIALOG_SAVING_LABEL if state.is_busy else VOID_DIALOG_SUBMIT_LABEL
        )
        self._void_cancel_button.disabled = state.is_busy
        self._void_dialog_error.value = state.dialog_error
        self._void_dialog_error.visible = bool(state.dialog_error)

