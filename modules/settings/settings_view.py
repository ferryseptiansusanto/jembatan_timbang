"""Pure Flet 1.x rendering of the Settings screen and the Ganti Password dialog.

The view only reads :class:`modules.settings.settings_state.SettingsState` and
delegates every user event to
:class:`modules.settings.settings_coordinator.SettingsCoordinator`
(``.cline/rules/02-architecture-mvvc.md``, ``03-flet-ui.md``):

* no ``sqlalchemy`` import, no database session, no business calculation - the
  ``Ambang Batas Valid`` box merely shows ``state.valid_threshold_display``,
* no ``update()`` call inside ``__init__`` (the coordinator repaints),
* only Flet >= 1.1.4 APIs (``ft.Button``, ``ft.Colors``, ``ft.Icons``, ...).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import flet as ft

from core import theme
from modules.settings.settings_state import (
    BAUDRATE_OPTIONS,
    FIELD_BASE_IMAGE_URL,
    FIELD_BAUDRATE,
    FIELD_CCTV_IN_URL,
    FIELD_CCTV_OUT_URL,
    FIELD_COM_PORT,
    FIELD_GATE_ENDPOINT_URL,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FIELD_LOADCELL_ERROR_PERCENT,
    FIELD_MIN_NET_WEIGHT_KG,
    FIELD_RFID_ANPR_ENDPOINT,
    PASSWORD_FIELD_CONFIRM,
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    PLUGIN_TOGGLES,
    TOGGLE_CCTV_ENABLED,
    TOGGLE_GATE_ENABLED,
    TOGGLE_RFID_ANPR_ENABLED,
    SettingsState,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import
    from modules.settings.settings_coordinator import SettingsCoordinator

__all__ = ["SettingsView"]

SCREEN_TITLE: Final = "Pengaturan Sistem"
SCREEN_SUBTITLE: Final = (
    "Konfigurasi indikator timbangan, parameter kalibrasi load cell, dan folder "
    "penyimpanan foto. Menu ini hanya untuk Admin atau Supervisor."
)
SAVE_LABEL: Final = "Simpan Pengaturan"
SAVING_LABEL: Final = "Menyimpan..."
RELOAD_LABEL: Final = "Muat Ulang"
RESTART_NOTE: Final = (
    "Perubahan Port COM dan Baudrate dipakai setelah aplikasi dijalankan ulang."
)
SUMMARY_TITLE: Final = "Ambang Batas Valid"
SUMMARY_FORMULA: Final = (
    "Margin Error = Jumlah Load Cell \u00d7 Kapasitas per Load Cell \u00d7 %Error "
    "\u00f7 100"
)
SUMMARY_THRESHOLD_FORMULA: Final = (
    "Ambang Batas Valid = Minimal Muatan Diterima + Margin Error"
)
INDICATOR_SECTION_TITLE: Final = "Indikator Timbangan (RS232)"
INDICATOR_SECTION_SUBTITLE: Final = (
    "Port serial dan baudrate indikator berat yang dibaca aplikasi."
)
CALIBRATION_SECTION_TITLE: Final = "Kalibrasi 2 Lapis Load Cell"
CALIBRATION_SECTION_SUBTITLE: Final = (
    "Empat parameter di bawah dipakai untuk menghitung ambang batas valid "
    "tiket penimbangan."
)
STORAGE_SECTION_TITLE: Final = "Penyimpanan Foto"
STORAGE_SECTION_SUBTITLE: Final = (
    "Folder bersama (NAS) untuk Foto Surat Jalan dan snapshot CCTV. Database "
    "hanya menyimpan path relatif."
)
MARGIN_LABEL: Final = "Margin Error Load Cell"
THRESHOLD_LABEL: Final = "Ambang Batas Valid"
REFERENCE_LABEL: Final = "Referensi perhitungan"
PASSWORD_DIALOG_TITLE: Final = "Ganti Password"
PASSWORD_DIALOG_SUBTITLE: Final = (
    "Masukkan password lama, lalu password baru minimal 8 karakter."
)
PASSWORD_SAVE_LABEL: Final = "Simpan Password"
PASSWORD_SAVING_LABEL: Final = "Menyimpan..."
PLUGIN_SECTION_TITLE: Final = "Hardware Plugins (Opsional)"
PLUGIN_SECTION_SUBTITLE: Final = (
    "Aktifkan perangkat tambahan yang terpasang di pos ini. Bila perangkat mati "
    "atau jaringan terputus, transaksi penimbangan tetap tersimpan."
)
PLUGIN_SWITCH_SPECS: Final[tuple[tuple[str, str, str], ...]] = (
    (
        TOGGLE_CCTV_ENABLED,
        "Snapshot CCTV",
        "Ambil gambar kamera saat Timbang 1 dan Timbang 2.",
    ),
    (
        TOGGLE_GATE_ENABLED,
        "Barrier Gate",
        "Buka palang otomatis setelah tiket berhasil disimpan.",
    ),
    (
        TOGGLE_RFID_ANPR_ENABLED,
        "RFID / ANPR",
        "Isi nomor polisi otomatis saat kendaraan mendekat.",
    ),
)
PLUGIN_URL_SPECS: Final[tuple[tuple[str, str, str, str], ...]] = (
    (
        FIELD_CCTV_IN_URL,
        "URL Snapshot Kamera Masuk",
        "http://192.168.1.10/snapshot.jpg",
        "CAMERA_OUTDOOR",
    ),
    (
        FIELD_CCTV_OUT_URL,
        "URL Snapshot Kamera Keluar",
        "http://192.168.1.11/snapshot.jpg",
        "VIDEOCAM",
    ),
    (
        FIELD_GATE_ENDPOINT_URL,
        "Endpoint Barrier Gate",
        "http://192.168.1.20/gate/open",
        "TRAFFIC",
    ),
    (
        FIELD_RFID_ANPR_ENDPOINT,
        "Endpoint RFID / ANPR",
        "http://192.168.1.30/read",
        "QR_CODE_SCANNER",
    ),
)
# A plugin endpoint stays read-only until its own switch is enabled: a typed URL
# without the matching switch never reaches ``scale_configs`` (Task T4.1.1).
PLUGIN_URL_TOGGLE: Final[dict[str, str]] = {
    FIELD_CCTV_IN_URL: TOGGLE_CCTV_ENABLED,
    FIELD_CCTV_OUT_URL: TOGGLE_CCTV_ENABLED,
    FIELD_GATE_ENDPOINT_URL: TOGGLE_GATE_ENABLED,
    FIELD_RFID_ANPR_ENDPOINT: TOGGLE_RFID_ANPR_ENABLED,
}

NUMERIC_FIELDS: Final[frozenset[str]] = frozenset(
    {
        FIELD_LOADCELL_COUNT,
        FIELD_LOADCELL_CAPACITY_KG,
        FIELD_LOADCELL_ERROR_PERCENT,
        FIELD_MIN_NET_WEIGHT_KG,
    }
)

FIELD_SPECS: Final[tuple[tuple[str, str, str, str], ...]] = (
    (FIELD_COM_PORT, "Port COM", "COM3", "CABLE"),
    (FIELD_BASE_IMAGE_URL, "Folder Penyimpanan Foto", "D:/timbang/images", "FOLDER"),
    (FIELD_LOADCELL_COUNT, "Jumlah Load Cell (pcs)", "4", "NUMBERS"),
    (FIELD_LOADCELL_CAPACITY_KG, "Kapasitas per Load Cell (kg)", "50000", "SCALE"),
    (
        FIELD_LOADCELL_ERROR_PERCENT,
        "Persentase Error (%)",
        "0.1",
        "PERCENT",
    ),
    (
        FIELD_MIN_NET_WEIGHT_KG,
        "Minimal Muatan Diterima (kg)",
        "50",
        "LOCAL_SHIPPING",
    ),
    *PLUGIN_URL_SPECS,
)

PASSWORD_SPECS: Final[tuple[tuple[str, str, str], ...]] = (
    (PASSWORD_FIELD_CURRENT, "Password Lama", "Masukkan password saat ini"),
    (PASSWORD_FIELD_NEW, "Password Baru", "Minimal 8 karakter"),
    (PASSWORD_FIELD_CONFIRM, "Konfirmasi Password Baru", "Ulangi password baru"),
)


class SettingsView:
    """Builds the Settings panel and the Ganti Password dialog from the state."""

    def __init__(
        self,
        state: SettingsState,
        coordinator: SettingsCoordinator,
    ) -> None:
        self.state = state
        self.coordinator = coordinator

        self._fields: dict[str, ft.TextField] = {}
        for name, label, hint, icon_name in FIELD_SPECS:
            self._fields[name] = ft.TextField(
                label=label,
                hint_text=hint,
                border=ft.OutlineInputBorder(),
                prefix_icon=getattr(ft.Icons, icon_name),
                keyboard_type=(
                    ft.KeyboardType.NUMBER if name in NUMERIC_FIELDS else None
                ),
                on_change=lambda event, field=name: self._handle_field_change(
                    field
                ),
                expand=True,
            )

        self._baudrate = ft.Dropdown(
            label="Baudrate",
            options=[
                ft.DropdownOption(key=value, text=value)
                for value in BAUDRATE_OPTIONS
            ],
            border=ft.OutlineInputBorder(),
            on_select=self._handle_baudrate_change,
            width=200,
        )

        self._switches: dict[str, ft.Switch] = {}
        for name, _, _ in PLUGIN_SWITCH_SPECS:
            self._switches[name] = ft.Switch(
                value=False,
                on_change=lambda event, field=name: self._handle_toggle(field),
            )

        self._save_button = ft.Button(
            content=SAVE_LABEL,
            icon=ft.Icons.SAVE,
            on_click=self._handle_save,
        )
        self._reload_button = ft.Button(
            content=RELOAD_LABEL,
            icon=ft.Icons.REFRESH,
            on_click=self._handle_reload,
        )
        self._progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )
        self._margin_text = ft.Text(
            "",
            size=theme.FONT_SIZE_TITLE,
            weight=ft.FontWeight.BOLD,
        )
        self._threshold_text = ft.Text(
            "",
            size=theme.FONT_SIZE_HEADLINE,
            weight=ft.FontWeight.BOLD,
            color=theme.BRAND_SEED_COLOR,
        )
        self._summary_note = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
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
        self._backup_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )

        self._password_fields: dict[str, ft.TextField] = {}
        for name, label, hint in PASSWORD_SPECS:
            self._password_fields[name] = ft.TextField(
                label=label,
                hint_text=hint,
                password=True,
                can_reveal_password=True,
                border=ft.OutlineInputBorder(),
                on_change=lambda event, field=name: (
                    self._handle_password_change(field)
                ),
            )
        self._password_error = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._password_success = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.SUCCESS_COLOR,
            visible=False,
        )
        self._password_save_button = ft.Button(
            content=PASSWORD_SAVE_LABEL,
            icon=ft.Icons.KEY,
            on_click=self._handle_password_submit,
        )
        self._password_progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )
        self._password_dialog: ft.AlertDialog | None = None
        self._root: ft.Control | None = None

    # ------------------------------------------------------------------
    # Controls exposed for the coordinator and the tests
    # ------------------------------------------------------------------
    @property
    def root(self) -> ft.Control | None:
        """The control returned by the last :meth:`build_panel` call."""
        return self._root

    @property
    def save_button(self) -> ft.Button:
        """The ``Simpan Pengaturan`` button reflecting ``state.can_save``."""
        return self._save_button

    @property
    def reload_button(self) -> ft.Button:
        """The ``Muat Ulang`` button."""
        return self._reload_button

    @property
    def threshold_text(self) -> ft.Text:
        """The read-only ``Ambang Batas Valid`` value."""
        return self._threshold_text

    @property
    def margin_text(self) -> ft.Text:
        """The read-only ``Margin Error Load Cell`` value."""
        return self._margin_text

    @property
    def error_text(self) -> ft.Text:
        """The red validation message."""
        return self._error_text

    @property
    def password_dialog(self) -> ft.AlertDialog | None:
        """The dialog returned by the last :meth:`build_password_dialog` call."""
        return self._password_dialog

    @property
    def password_save_button(self) -> ft.Button:
        """The submit button of the password dialog."""
        return self._password_save_button

    def field(self, name: str) -> ft.TextField:
        """Return one form input by field name."""
        return self._fields[name]

    def password_field(self, name: str) -> ft.TextField:
        """Return one password dialog input by field name."""
        return self._password_fields[name]

    def plugin_switch(self, name: str) -> ft.Switch:
        """Return one hardware plugin enable switch by column name."""
        return self._switches[name]

    @property
    def plugin_switches(self) -> tuple[ft.Switch, ...]:
        """Every hardware plugin switch in display order."""
        return tuple(self._switches.values())

    @property
    def baudrate_dropdown(self) -> ft.Dropdown:
        """The baudrate selector."""
        return self._baudrate

    # ------------------------------------------------------------------
    # Panel builder
    # ------------------------------------------------------------------
    def build_panel(self) -> ft.Control:
        """Build the whole Settings screen from the current state."""
        self._root = ft.Container(
            expand=True,
            bgcolor=theme.APP_BACKGROUND_COLOR,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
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
                    self._error_text,
                    self._success_text,
                    self._build_indicator_section(),
                    self._build_calibration_section(),
                    self._build_summary_section(),
                    self._build_storage_section(),
                    self._build_plugin_section(),
                    self._build_actions(),
                ],
                spacing=theme.SPACING_MD,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
        )
        self.refresh()
        return self._root

    def _build_card(
        self,
        title: str,
        subtitle: str,
        controls: list[ft.Control],
    ) -> ft.Control:
        """Wrap ``controls`` into one titled white card."""
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_MD,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    ft.Text(
                        title,
                        size=theme.FONT_SIZE_TITLE,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        subtitle,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    *controls,
                ],
                spacing=theme.SPACING_SM,
            ),
        )

    def _build_indicator_section(self) -> ft.Control:
        """Indicator port + baudrate + restart hint."""
        return self._build_card(
            INDICATOR_SECTION_TITLE,
            INDICATOR_SECTION_SUBTITLE,
            [
                ft.Row(
                    controls=[self._fields[FIELD_COM_PORT], self._baudrate],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                ft.Text(
                    RESTART_NOTE,
                    size=theme.FONT_SIZE_CAPTION,
                    color=theme.WARNING_COLOR,
                ),
            ],
        )

    def _build_calibration_section(self) -> ft.Control:
        """The four load cell parameters in a 2x2 grid."""
        return self._build_card(
            CALIBRATION_SECTION_TITLE,
            CALIBRATION_SECTION_SUBTITLE,
            [
                ft.Row(
                    controls=[
                        self._fields[FIELD_LOADCELL_COUNT],
                        self._fields[FIELD_LOADCELL_CAPACITY_KG],
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                ft.Row(
                    controls=[
                        self._fields[FIELD_LOADCELL_ERROR_PERCENT],
                        self._fields[FIELD_MIN_NET_WEIGHT_KG],
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
            ],
        )

    def _build_summary_section(self) -> ft.Control:
        """Read-only ``Ambang Batas Valid`` box computed by the Logic layer."""
        return ft.Container(
            bgcolor=theme.HIGHLIGHT_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_MD,
            border=ft.Border.all(1, theme.BRAND_SEED_COLOR),
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Icon(
                                ft.Icons.CALCULATE,
                                color=theme.BRAND_SEED_COLOR,
                            ),
                            ft.Text(
                                SUMMARY_TITLE,
                                size=theme.FONT_SIZE_TITLE,
                                weight=ft.FontWeight.BOLD,
                            ),
                        ],
                        spacing=theme.SPACING_SM,
                    ),
                    ft.Text(
                        SUMMARY_FORMULA,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    ft.Text(
                        SUMMARY_THRESHOLD_FORMULA,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    ft.Row(
                        controls=[
                            ft.Column(
                                controls=[
                                    ft.Text(
                                        MARGIN_LABEL,
                                        size=theme.FONT_SIZE_CAPTION,
                                        color=theme.MUTED_TEXT_COLOR,
                                    ),
                                    self._margin_text,
                                ],
                                spacing=0,
                                tight=True,
                            ),
                            ft.Column(
                                controls=[
                                    ft.Text(
                                        THRESHOLD_LABEL,
                                        size=theme.FONT_SIZE_CAPTION,
                                        color=theme.MUTED_TEXT_COLOR,
                                    ),
                                    ft.Row(
                                        controls=[
                                            self._threshold_text,
                                            ft.Text(
                                                "kg",
                                                size=theme.FONT_SIZE_BODY,
                                                color=theme.MUTED_TEXT_COLOR,
                                            ),
                                        ],
                                        spacing=theme.SPACING_XS,
                                        vertical_alignment=(
                                            ft.CrossAxisAlignment.CENTER
                                        ),
                                    ),
                                ],
                                spacing=0,
                                tight=True,
                            ),
                        ],
                        spacing=theme.SPACING_XL,
                    ),
                    self._summary_note,
                ],
                spacing=theme.SPACING_XS,
            ),
        )

    def _build_storage_section(self) -> ft.Control:
        """Shared image folder (``BASE_IMAGE_URL`` equivalent)."""
        return self._build_card(
            STORAGE_SECTION_TITLE,
            STORAGE_SECTION_SUBTITLE,
            [self._fields[FIELD_BASE_IMAGE_URL], self._backup_text],
        )

    def _build_plugin_section(self) -> ft.Control:
        """Enable switches plus the HTTP endpoint of every optional device."""
        switch_rows: list[ft.Control] = []
        for name, label, hint in PLUGIN_SWITCH_SPECS:
            switch_rows.append(
                ft.Row(
                    controls=[
                        self._switches[name],
                        ft.Column(
                            controls=[
                                ft.Text(
                                    label,
                                    size=theme.FONT_SIZE_BODY,
                                    weight=ft.FontWeight.BOLD,
                                ),
                                ft.Text(
                                    hint,
                                    size=theme.FONT_SIZE_CAPTION,
                                    color=theme.MUTED_TEXT_COLOR,
                                ),
                            ],
                            spacing=0,
                            tight=True,
                            expand=True,
                        ),
                    ],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                )
            )
        url_fields = [
            self._fields[name] for name, _, _, _ in PLUGIN_URL_SPECS
        ]
        return self._build_card(
            PLUGIN_SECTION_TITLE,
            PLUGIN_SECTION_SUBTITLE,
            [*switch_rows, *url_fields],
        )

    def _build_actions(self) -> ft.Control:
        """Save / reload buttons plus the busy indicator."""
        return ft.Row(
            controls=[
                self._save_button,
                self._reload_button,
                self._progress,
            ],
            spacing=theme.SPACING_SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    # ------------------------------------------------------------------
    # State driven refresh (never calls update() itself)
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        """Repaint every control from the current :class:`SettingsState`."""
        state = self.state
        for name, field in self._fields.items():
            field.value = state.input_value(name)
            field.disabled = state.is_busy
        self._baudrate.value = state.input_value(FIELD_BAUDRATE)
        self._baudrate.disabled = state.is_busy
        for name, switch in self._switches.items():
            switch.value = state.toggle_value(name)
            switch.disabled = state.is_busy
        for name, toggle in PLUGIN_URL_TOGGLE.items():
            field = self._fields.get(name)
            if field is None:  # pragma: no cover - defensive, specs are static
                continue
            field.disabled = state.is_busy or not state.toggle_value(toggle)
        self._save_button.disabled = not state.can_save
        self._reload_button.disabled = state.is_busy
        self._save_button.content = SAVING_LABEL if state.is_saving else SAVE_LABEL
        self._progress.visible = state.is_busy
        self._error_text.value = state.error_message
        self._error_text.visible = bool(state.error_message)
        self._success_text.value = state.success_message
        self._success_text.visible = bool(state.success_message)
        self._margin_text.value = state.margin_error_display
        self._threshold_text.value = state.valid_threshold_display
        self._summary_note.value = state.summary_message
        self._summary_note.color = (
            theme.WARNING_COLOR if state.summary_message else theme.MUTED_TEXT_COLOR
        )
        self._backup_text.value = (
            f"Backup terakhir: {state.last_backup_name}"
            if state.last_backup_name
            else ""
        )

    # ------------------------------------------------------------------
    # Ganti Password dialog
    # ------------------------------------------------------------------
    def build_password_dialog(self) -> ft.AlertDialog:
        """Build the ``File > Ganti Password`` dialog."""
        self._password_dialog = ft.AlertDialog(
            modal=True,
            title=PASSWORD_DIALOG_TITLE,
            content=ft.Column(
                controls=[
                    ft.Text(
                        PASSWORD_DIALOG_SUBTITLE,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    *(
                        self._password_fields[name]
                        for name, _, _ in PASSWORD_SPECS
                    ),
                    self._password_error,
                    self._password_success,
                ],
                spacing=theme.SPACING_SM,
                tight=True,
                width=420,
            ),
            actions=[
                ft.Button(
                    content="Batal",
                    on_click=self._handle_password_cancel,
                ),
                self._password_save_button,
                self._password_progress,
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.refresh_password_dialog()
        return self._password_dialog

    def refresh_password_dialog(self) -> None:
        """Repaint the password dialog from the current state."""
        state = self.state
        for name, field in self._password_fields.items():
            field.value = state.password_value(name)
            field.disabled = state.is_changing_password
        self._password_save_button.disabled = not state.can_submit_password
        self._password_save_button.content = (
            PASSWORD_SAVING_LABEL
            if state.is_changing_password
            else PASSWORD_SAVE_LABEL
        )
        self._password_progress.visible = state.is_changing_password
        self._password_error.value = state.password_error_message
        self._password_error.visible = bool(state.password_error_message)
        self._password_success.value = state.password_success_message
        self._password_success.visible = bool(state.password_success_message)

    # ------------------------------------------------------------------
    # Event delegation to the coordinator
    # ------------------------------------------------------------------
    def _handle_field_change(self, name: str) -> None:
        """Delegate a form edit to the coordinator."""
        self.coordinator.update_input(name, self._fields[name].value)

    def _handle_baudrate_change(self, event: object | None = None) -> None:
        """Delegate a baudrate selection to the coordinator."""
        self.coordinator.update_input(FIELD_BAUDRATE, self._baudrate.value)

    def _handle_save(self, event: object | None = None) -> None:
        """Delegate the ``Simpan Pengaturan`` click to the coordinator."""
        self.coordinator.save_settings()

    def _handle_reload(self, event: object | None = None) -> None:
        """Delegate the ``Muat Ulang`` click to the coordinator."""
        self.coordinator.reload_settings()

    def _handle_toggle(self, name: str) -> None:
        """Delegate a hardware plugin switch to the coordinator."""
        self.coordinator.update_toggle(name, self._switches[name].value)

    def _handle_password_change(self, name: str) -> None:
        """Delegate a password dialog edit to the coordinator."""
        self.coordinator.update_password_input(
            name, self._password_fields[name].value
        )

    def _handle_password_submit(self, event: object | None = None) -> None:
        """Delegate the password dialog submit to the coordinator."""
        self.coordinator.submit_change_password()

    def _handle_password_cancel(self, event: object | None = None) -> None:
        """Delegate the password dialog cancel to the coordinator."""
        self.coordinator.cancel_change_password()





