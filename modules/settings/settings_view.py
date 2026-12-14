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
    CAMERA_ROLE_LABELS,
    CAMERA_ROLES,
    CAMERA_TRIGGER_LABELS,
    CAMERA_TRIGGERS,
    DATA_BITS_OPTIONS,
    FIELD_BASE_IMAGE_URL,
    FIELD_BAUDRATE,
    FIELD_CAMERA_CODE,
    FIELD_CAMERA_ENABLED,
    FIELD_CAMERA_NAME,
    FIELD_CAMERA_PREVIEW,
    FIELD_CAMERA_ROLE,
    FIELD_CAMERA_SOURCE,
    FIELD_CAMERA_TIMEOUT,
    FIELD_CAMERA_TRIGGER,
    FIELD_COM_PORT,
    FIELD_DATA_BITS,
    FIELD_FLOW_CONTROL,
    FIELD_GATE_ENDPOINT_URL,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FIELD_LOADCELL_ERROR_PERCENT,
    FIELD_MIN_NET_WEIGHT_KG,
    FIELD_PARITY,
    FIELD_RFID_ANPR_ENDPOINT,
    FIELD_STOP_BITS,
    FIELD_USER_CONFIRM,
    FIELD_USER_FULL_NAME,
    FIELD_USER_PASSWORD,
    FIELD_USER_PIN,
    FIELD_USER_ROLE,
    FIELD_USER_USERNAME,
    FLOW_CONTROL_OPTIONS,
    PARITY_OPTIONS,
    PASSWORD_FIELD_CONFIRM,
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    PLUGIN_TOGGLES,
    ROLE_OPTIONS,
    STOP_BITS_OPTIONS,
    TOGGLE_CCTV_ENABLED,
    TOGGLE_GATE_ENABLED,
    TOGGLE_RFID_ANPR_ENABLED,
    UNCONFIGURED_CAMERA_SOURCE,
    USER_SECRET_FIELDS,
    CameraRow,
    SettingsState,
    UserRow,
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
    "Seluruh parameter serial langsung dipakai setelah pengaturan disimpan; "
    "pembaca indikator dimuat ulang otomatis tanpa menutup aplikasi."
)
FRAME_NOTE: Final = (
    "Data Bits, Parity, dan Stop Bits harus sama dengan manual indikator "
    "(indikator lama sering memakai 7-E-1). Flow control hanya diperlukan bila "
    "kabel handshake RTS/CTS atau XON/XOFF terpasang."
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
    "Port serial, baudrate, dan format frame (data bits, parity, stop bits) "
    "indikator berat yang dibaca aplikasi."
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
    "atau jaringan terputus, transaksi penimbangan tetap tersimpan. Kamera "
    "snapshot diatur terpisah pada kartu Kamera Per Peran di bawah."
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
    FIELD_GATE_ENDPOINT_URL: TOGGLE_GATE_ENABLED,
    FIELD_RFID_ANPR_ENDPOINT: TOGGLE_RFID_ANPR_ENABLED,
}

CAMERA_SECTION_TITLE: Final = "Kamera Per Peran (PLATE / LOAD / DO)"
CAMERA_SECTION_SUBTITLE: Final = (
    "Satu peran hanya boleh memiliki satu kamera. Layar penimbangan memakai "
    "kamera Nomor Polisi, Muatan, dan Surat Jalan ini untuk mengambil snapshot "
    "saat Timbang 1 dan/atau Timbang 2."
)
CAMERA_NOTE: Final = (
    "Sumber gambar boleh berupa snapshot HTTP (boleh dengan user:password@), "
    "kanal RTSP/RTMP DVR, atau webcam:0 untuk kamera laptop."
)
CAMERA_LIST_EMPTY: Final = (
    "Belum ada kamera terdaftar. Klik Kamera Baru untuk menambah kamera."
)
CAMERA_NEW_LABEL: Final = "Kamera Baru"
CAMERA_SAVE_LABEL: Final = "Simpan Kamera"
CAMERA_SAVING_LABEL: Final = "Menyimpan..."
CAMERA_DELETE_LABEL: Final = "Hapus Kamera"
CAMERA_TEST_LABEL: Final = "Uji Koneksi"
CAMERA_TESTING_LABEL: Final = "Menguji..."
CAMERA_ENABLED_LABEL: Final = "Kamera diaktifkan"
CAMERA_PREVIEW_LABEL: Final = "Tampilkan pratinjau di layar timbang"
CAMERA_NO_SOURCE_LABEL: Final = "Isi sumber gambar untuk menguji koneksi."
CAMERA_COLUMN_TITLES: Final[tuple[str, ...]] = (
    "Kode",
    "Nama",
    "Peran",
    "Pemicu",
    "Sumber Gambar",
    "Batas Waktu",
    "Status",
)
CAMERA_TEXT_SPECS: Final[tuple[tuple[str, str, str, str], ...]] = (
    (FIELD_CAMERA_CODE, "Kode Kamera", "CAM-PLAT", "TAG"),
    (FIELD_CAMERA_NAME, "Nama Kamera", "Kamera Nomor Polisi", "BADGE"),
    (FIELD_CAMERA_SOURCE, "Sumber Gambar", "webcam:0 | rtsp://...", "LINK"),
    (FIELD_CAMERA_TIMEOUT, "Batas Waktu Potret (detik)", "5.00", "TIMER"),
)

# --- Manajemen User (Task 5.6.1) ---------------------------------------------
USER_SECTION_TITLE: Final = "Manajemen User"
USER_SECTION_SUBTITLE: Final = (
    "Tambah akun operator, supervisor, atau administrator. Akun tidak pernah "
    "dihapus permanen: menonaktifkannya menjaga jejak audit tiket tetap utuh."
)
USER_LIST_EMPTY: Final = (
    "Belum ada akun pengguna. Klik User Baru untuk menambah akun."
)
USER_NOTE: Final = (
    "Password dan PIN hanya disimpan sebagai digest; biarkan kosong saat "
    "mengubah akun untuk mempertahankan nilai lama. PIN enam digit dipakai "
    "untuk otorisasi pembatalan tiket dan koreksi berat."
)
USER_NEW_LABEL: Final = "User Baru"
USER_SAVE_LABEL: Final = "Simpan User"
USER_SAVING_LABEL: Final = "Menyimpan..."
USER_DEACTIVATE_LABEL: Final = "Nonaktifkan"
USER_ACTIVATE_LABEL: Final = "Aktifkan"
USER_ACTIVE_SWITCH_LABEL: Final = "Akun aktif"
USER_COLUMN_TITLES: Final[tuple[str, ...]] = (
    "Username",
    "Nama Lengkap",
    "Peran",
    "Status",
)
USER_TEXT_SPECS: Final[tuple[tuple[str, str, str, str], ...]] = (
    (FIELD_USER_USERNAME, "Username", "operator1", "PERSON"),
    (FIELD_USER_FULL_NAME, "Nama Lengkap", "Nama lengkap pengguna", "BADGE"),
    (FIELD_USER_PASSWORD, "Password", "Minimal 8 karakter", "LOCK"),
    (FIELD_USER_CONFIRM, "Konfirmasi Password", "Ulangi password", "LOCK"),
    (FIELD_USER_PIN, "PIN Otorisasi", "6 digit angka", "LOCK"),
)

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

        self._data_bits = self._build_choice(
            "Data Bits",
            tuple((value, value) for value in DATA_BITS_OPTIONS),
            FIELD_DATA_BITS,
        )
        self._parity = self._build_choice(
            "Parity",
            PARITY_OPTIONS,
            FIELD_PARITY,
            width=180,
        )
        self._stop_bits = self._build_choice(
            "Stop Bits",
            tuple((value, value) for value in STOP_BITS_OPTIONS),
            FIELD_STOP_BITS,
        )
        self._flow_control = self._build_choice(
            "Flow Control",
            FLOW_CONTROL_OPTIONS,
            FIELD_FLOW_CONTROL,
            width=180,
        )
        # Frame selectors repaint from the state like the baudrate dropdown.
        self._choices: dict[str, ft.Dropdown] = {
            FIELD_DATA_BITS: self._data_bits,
            FIELD_PARITY: self._parity,
            FIELD_STOP_BITS: self._stop_bits,
            FIELD_FLOW_CONTROL: self._flow_control,
        }

        self._switches: dict[str, ft.Switch] = {}
        for name, _, _ in PLUGIN_SWITCH_SPECS:
            self._switches[name] = ft.Switch(
                value=False,
                on_change=lambda event, field=name: self._handle_toggle(field),
            )

        # --- Camera per role editor (Task 5.5.2) --------------------------
        self._camera_fields: dict[str, ft.TextField] = {}
        for name, label, hint, icon_name in CAMERA_TEXT_SPECS:
            self._camera_fields[name] = ft.TextField(
                label=label,
                hint_text=hint,
                border=ft.OutlineInputBorder(),
                prefix_icon=getattr(ft.Icons, icon_name),
                keyboard_type=(
                    ft.KeyboardType.NUMBER
                    if name == FIELD_CAMERA_TIMEOUT
                    else None
                ),
                on_change=lambda event, field=name: self._handle_camera_change(
                    field
                ),
                expand=True,
            )
        self._camera_role = self._build_camera_choice(
            "Peran Kamera", CAMERA_ROLE_LABELS, FIELD_CAMERA_ROLE
        )
        self._camera_trigger = self._build_camera_choice(
            "Pemicu Potret", CAMERA_TRIGGER_LABELS, FIELD_CAMERA_TRIGGER
        )
        self._camera_choices: dict[str, ft.Dropdown] = {
            FIELD_CAMERA_ROLE: self._camera_role,
            FIELD_CAMERA_TRIGGER: self._camera_trigger,
        }
        self._camera_switches: dict[str, ft.Switch] = {}
        for name, label in (
            (FIELD_CAMERA_ENABLED, CAMERA_ENABLED_LABEL),
            (FIELD_CAMERA_PREVIEW, CAMERA_PREVIEW_LABEL),
        ):
            self._camera_switches[name] = ft.Switch(
                label=label,
                value=False,
                on_change=lambda event, field=name: self._handle_camera_flag(
                    field
                ),
            )
        self._camera_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text(title, weight=ft.FontWeight.BOLD))
                for title in CAMERA_COLUMN_TITLES
            ],
            rows=[],
            heading_row_color=theme.HIGHLIGHT_BACKGROUND_COLOR,
            column_spacing=theme.SPACING_LG,
        )
        self._camera_empty_text = ft.Text(
            CAMERA_LIST_EMPTY,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=True,
        )
        self._camera_title = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            weight=ft.FontWeight.BOLD,
        )
        self._camera_test_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )
        self._camera_new_button = ft.Button(
            content=CAMERA_NEW_LABEL,
            icon=ft.Icons.ADD,
            on_click=self._handle_camera_new,
        )
        self._camera_save_button = ft.Button(
            content=CAMERA_SAVE_LABEL,
            icon=ft.Icons.SAVE,
            on_click=self._handle_camera_save,
        )
        self._camera_delete_button = ft.Button(
            content=CAMERA_DELETE_LABEL,
            icon=ft.Icons.DELETE_OUTLINE,
            on_click=self._handle_camera_delete,
        )
        self._camera_test_button = ft.Button(
            content=CAMERA_TEST_LABEL,
            icon=ft.Icons.WIFI_TETHERING,
            on_click=self._handle_camera_test,
        )
        self._camera_progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )

        # --- User management (Task 5.6.1) --------------------------------
        self._user_fields: dict[str, ft.TextField] = {}
        for name, label, hint, icon_name in USER_TEXT_SPECS:
            is_secret = name in USER_SECRET_FIELDS
            self._user_fields[name] = ft.TextField(
                label=label,
                hint_text=hint,
                border=ft.OutlineInputBorder(),
                prefix_icon=getattr(ft.Icons, icon_name),
                password=is_secret,
                can_reveal_password=is_secret,
                on_change=lambda event, field=name: self._handle_user_change(
                    field
                ),
                expand=True,
            )
        self._user_role = ft.Dropdown(
            label="Peran",
            options=[
                ft.DropdownOption(key=value, text=text)
                for value, text in ROLE_OPTIONS
            ],
            border=ft.OutlineInputBorder(),
            on_select=lambda event: self._handle_user_change(FIELD_USER_ROLE),
            width=220,
        )
        self._user_active_switch = ft.Switch(
            label=USER_ACTIVE_SWITCH_LABEL,
            value=True,
            on_change=lambda event: self._handle_user_active(),
        )
        self._user_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text(title, weight=ft.FontWeight.BOLD))
                for title in USER_COLUMN_TITLES
            ],
            rows=[],
            heading_row_color=theme.HIGHLIGHT_BACKGROUND_COLOR,
            column_spacing=theme.SPACING_LG,
        )
        self._user_empty_text = ft.Text(
            USER_LIST_EMPTY,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=True,
        )
        self._user_title = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            weight=ft.FontWeight.BOLD,
        )
        self._user_new_button = ft.Button(
            content=USER_NEW_LABEL,
            icon=ft.Icons.PERSON_ADD,
            on_click=self._handle_user_new,
        )
        self._user_save_button = ft.Button(
            content=USER_SAVE_LABEL,
            icon=ft.Icons.SAVE,
            on_click=self._handle_user_save,
        )
        self._user_toggle_button = ft.Button(
            content=USER_DEACTIVATE_LABEL,
            icon=ft.Icons.BLOCK,
            on_click=self._handle_user_toggle,
        )
        self._user_progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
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

    def camera_field(self, name: str) -> ft.TextField:
        """Return one camera editor text field by state field name."""
        return self._camera_fields[name]

    def camera_dropdown(self, name: str) -> ft.Dropdown:
        """Return the camera role or trigger dropdown."""
        return self._camera_choices[name]

    def camera_switch(self, name: str) -> ft.Switch:
        """Return the ``enabled`` or ``preview`` switch of the editor."""
        return self._camera_switches[name]

    @property
    def camera_table(self) -> ft.DataTable:
        """The selectable list of stored cameras."""
        return self._camera_table

    @property
    def camera_empty_text(self) -> ft.Text:
        """Hint shown while no camera is registered."""
        return self._camera_empty_text

    @property
    def camera_title(self) -> ft.Text:
        """Header of the camera form (``Kamera Baru`` or the selected code)."""
        return self._camera_title

    @property
    def camera_test_text(self) -> ft.Text:
        """Result of the last ``Uji Koneksi`` attempt."""
        return self._camera_test_text

    @property
    def camera_new_button(self) -> ft.Button:
        """``Kamera Baru`` button."""
        return self._camera_new_button

    @property
    def camera_save_button(self) -> ft.Button:
        """``Simpan Kamera`` button."""
        return self._camera_save_button

    @property
    def camera_delete_button(self) -> ft.Button:
        """``Hapus Kamera`` button."""
        return self._camera_delete_button

    @property
    def camera_test_button(self) -> ft.Button:
        """``Uji Koneksi`` button."""
        return self._camera_test_button

    def user_field(self, name: str) -> ft.TextField:
        """Return one user editor text field by state field name."""
        return self._user_fields[name]

    @property
    def user_role_dropdown(self) -> ft.Dropdown:
        """The ``Peran`` dropdown of the user editor."""
        return self._user_role

    @property
    def user_active_switch(self) -> ft.Switch:
        """The ``Akun aktif`` switch of the user editor."""
        return self._user_active_switch

    @property
    def user_table(self) -> ft.DataTable:
        """The selectable list of stored accounts."""
        return self._user_table

    @property
    def user_empty_text(self) -> ft.Text:
        """Hint shown while no account is registered."""
        return self._user_empty_text

    @property
    def user_title(self) -> ft.Text:
        """Header of the user form (``Pengguna Baru`` or the username)."""
        return self._user_title

    @property
    def user_new_button(self) -> ft.Button:
        """``User Baru`` button."""
        return self._user_new_button

    @property
    def user_save_button(self) -> ft.Button:
        """``Simpan User`` button."""
        return self._user_save_button

    @property
    def user_toggle_button(self) -> ft.Button:
        """``Nonaktifkan`` / ``Aktifkan`` button."""
        return self._user_toggle_button

    @property
    def baudrate_dropdown(self) -> ft.Dropdown:
        """The baudrate selector."""
        return self._baudrate

    @property
    def frame_dropdowns(self) -> tuple[ft.Dropdown, ...]:
        """Data bits, parity, stop bits, and flow control selectors."""
        return tuple(self._choices.values())

    def dropdown(self, name: str) -> ft.Dropdown:
        """Return the baudrate or UART frame selector by field name."""
        if name == FIELD_BAUDRATE:
            return self._baudrate
        return self._choices[name]

    def frame_dropdown(self, name: str) -> ft.Dropdown:
        """Return one UART frame selector by field name."""
        return self._choices[name]

    @property
    def data_bits_dropdown(self) -> ft.Dropdown:
        """The data bits selector."""
        return self._data_bits

    @property
    def parity_dropdown(self) -> ft.Dropdown:
        """The parity selector."""
        return self._parity

    @property
    def stop_bits_dropdown(self) -> ft.Dropdown:
        """The stop bits selector."""
        return self._stop_bits

    @property
    def flow_control_dropdown(self) -> ft.Dropdown:
        """The flow control selector."""
        return self._flow_control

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
                    self._build_camera_section(),
                    self._build_user_section(),
                    self._build_actions(),
                ],
                spacing=theme.SPACING_MD,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
        )
        self.refresh()
        return self._root

    def _build_choice(
        self,
        label: str,
        options: tuple[tuple[str, str], ...],
        field: str,
        *,
        width: int = 160,
    ) -> ft.Dropdown:
        """Build one dropdown whose selection updates ``field`` in the state."""
        return ft.Dropdown(
            label=label,
            options=[
                ft.DropdownOption(key=value, text=text) for value, text in options
            ],
            border=ft.OutlineInputBorder(),
            on_select=lambda event: self._handle_choice_change(field),
            width=width,
        )

    def _build_camera_choice(
        self,
        label: str,
        labels: dict[str, str],
        field: str,
        *,
        width: int = 220,
    ) -> ft.Dropdown:
        """Build the camera ``role``/``trigger`` dropdown of the editor."""
        return ft.Dropdown(
            label=label,
            options=[
                ft.DropdownOption(key=value, text=text)
                for value, text in labels.items()
            ],
            border=ft.OutlineInputBorder(),
            on_select=lambda event: self._handle_camera_change(field),
            width=width,
        )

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
        """Indicator port + UART frame selectors + restart hint."""
        return self._build_card(
            INDICATOR_SECTION_TITLE,
            INDICATOR_SECTION_SUBTITLE,
            [
                ft.Row(
                    controls=[self._fields[FIELD_COM_PORT], self._baudrate],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                ft.Row(
                    controls=[
                        self._data_bits,
                        self._parity,
                        self._stop_bits,
                        self._flow_control,
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                ft.Text(
                    FRAME_NOTE,
                    size=theme.FONT_SIZE_CAPTION,
                    color=theme.MUTED_TEXT_COLOR,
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

    def _build_camera_section(self) -> ft.Control:
        """Camera list plus the CRUD / ``Uji Koneksi`` editor (Task 5.5.2)."""
        return self._build_card(
            CAMERA_SECTION_TITLE,
            CAMERA_SECTION_SUBTITLE,
            [
                self._camera_table,
                self._camera_empty_text,
                ft.Row(controls=[self._camera_new_button], spacing=theme.SPACING_SM),
                ft.Divider(),
                self._camera_title,
                ft.Row(
                    controls=[
                        self._camera_fields[FIELD_CAMERA_CODE],
                        self._camera_fields[FIELD_CAMERA_NAME],
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                ft.Row(
                    controls=[
                        self._camera_role,
                        self._camera_trigger,
                        self._camera_fields[FIELD_CAMERA_TIMEOUT],
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                self._camera_fields[FIELD_CAMERA_SOURCE],
                ft.Row(
                    controls=list(self._camera_switches.values()),
                    spacing=theme.SPACING_LG,
                ),
                ft.Text(
                    CAMERA_NOTE,
                    size=theme.FONT_SIZE_CAPTION,
                    color=theme.MUTED_TEXT_COLOR,
                ),
                self._camera_test_text,
                ft.Row(
                    controls=[
                        self._camera_save_button,
                        self._camera_test_button,
                        self._camera_delete_button,
                        self._camera_progress,
                    ],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
        )

    def _build_camera_row(self, camera: CameraRow) -> ft.DataRow:
        """Build one selectable ``DataRow`` of the camera list."""
        status = "Aktif" if camera.is_enabled else "Nonaktif"
        if not camera.is_configured:
            status = f"{status} (belum ada sumber)"
        return ft.DataRow(
            cells=[
                ft.DataCell(ft.Text(camera.code)),
                ft.DataCell(ft.Text(camera.name)),
                ft.DataCell(ft.Text(camera.role_label)),
                ft.DataCell(ft.Text(camera.trigger_label)),
                ft.DataCell(ft.Text(camera.source_display)),
                ft.DataCell(ft.Text(f"{camera.timeout_s} s")),
                ft.DataCell(ft.Text(status)),
            ],
            selected=camera.id == self.state.selected_camera_id,
            on_select_change=lambda event, camera_id=camera.id: (
                self._handle_camera_select(camera_id)
            ),
        )

    def _build_user_section(self) -> ft.Control:
        """User list plus the add/edit/deactivate editor (Task 5.6.1)."""
        return self._build_card(
            USER_SECTION_TITLE,
            USER_SECTION_SUBTITLE,
            [
                self._user_table,
                self._user_empty_text,
                ft.Row(controls=[self._user_new_button], spacing=theme.SPACING_SM),
                ft.Divider(),
                self._user_title,
                ft.Row(
                    controls=[
                        self._user_fields[FIELD_USER_USERNAME],
                        self._user_fields[FIELD_USER_FULL_NAME],
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                ft.Row(
                    controls=[
                        self._user_fields[FIELD_USER_PASSWORD],
                        self._user_fields[FIELD_USER_CONFIRM],
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                ft.Row(
                    controls=[
                        self._user_fields[FIELD_USER_PIN],
                        self._user_role,
                        self._user_active_switch,
                    ],
                    spacing=theme.SPACING_MD,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Text(
                    USER_NOTE,
                    size=theme.FONT_SIZE_CAPTION,
                    color=theme.MUTED_TEXT_COLOR,
                ),
                ft.Row(
                    controls=[
                        self._user_save_button,
                        self._user_toggle_button,
                        self._user_progress,
                    ],
                    spacing=theme.SPACING_SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
        )

    def _build_user_row(self, user: UserRow) -> ft.DataRow:
        """Build one selectable ``DataRow`` of the account list."""
        return ft.DataRow(
            cells=[
                ft.DataCell(ft.Text(user.username)),
                ft.DataCell(ft.Text(user.full_name)),
                ft.DataCell(ft.Text(user.role_label)),
                ft.DataCell(ft.Text(user.status_label)),
            ],
            selected=user.id == self.state.selected_user_id,
            on_select_change=lambda event, user_id=user.id: (
                self._handle_user_select(user_id)
            ),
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
        for name, dropdown in self._choices.items():
            dropdown.value = state.input_value(name)
            dropdown.disabled = state.is_busy
        for name, switch in self._switches.items():
            switch.value = state.toggle_value(name)
            switch.disabled = state.is_busy
        for name, toggle in PLUGIN_URL_TOGGLE.items():
            field = self._fields.get(name)
            if field is None:  # pragma: no cover - defensive, specs are static
                continue
            field.disabled = state.is_busy or not state.toggle_value(toggle)
        self._refresh_camera_editor()
        self._refresh_user_editor()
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

    def _refresh_camera_editor(self) -> None:
        """Repaint the camera list, form, and ``Uji Koneksi`` feedback."""
        state = self.state
        self._camera_table.rows = [
            self._build_camera_row(camera) for camera in state.cameras
        ]
        self._camera_empty_text.visible = not state.has_cameras
        self._camera_title.value = state.camera_title
        self._camera_title.color = (
            theme.BRAND_SEED_COLOR
            if state.selected_camera is not None
            else theme.MUTED_TEXT_COLOR
        )
        for name, field in self._camera_fields.items():
            field.value = state.camera_value(name)
            field.disabled = state.is_camera_busy
        for name, dropdown in self._camera_choices.items():
            dropdown.value = state.camera_value(name)
            dropdown.disabled = state.is_camera_busy
        for name, switch in self._camera_switches.items():
            switch.value = state.camera_flag(name)
            switch.disabled = state.is_camera_busy
        self._camera_new_button.disabled = state.is_camera_busy
        self._camera_save_button.disabled = not state.can_save_camera
        self._camera_save_button.content = (
            CAMERA_SAVING_LABEL if state.is_camera_busy else CAMERA_SAVE_LABEL
        )
        self._camera_delete_button.disabled = not state.can_delete_camera
        self._camera_test_button.disabled = not state.can_test_camera
        self._camera_test_button.content = (
            CAMERA_TESTING_LABEL if state.is_camera_busy else CAMERA_TEST_LABEL
        )
        self._camera_progress.visible = state.is_camera_busy
        self._camera_test_text.value = state.camera_test_message
        self._camera_test_text.visible = bool(state.camera_test_message)
        self._camera_test_text.color = (
            theme.SUCCESS_COLOR if state.camera_test_ok else theme.DANGER_COLOR
        )

    def _refresh_user_editor(self) -> None:
        """Repaint the account list, form, and status toggle."""
        state = self.state
        self._user_table.rows = [
            self._build_user_row(user) for user in state.users
        ]
        self._user_empty_text.visible = not state.has_users
        self._user_title.value = state.user_title
        self._user_title.color = (
            theme.BRAND_SEED_COLOR
            if state.selected_user is not None
            else theme.MUTED_TEXT_COLOR
        )
        for name, field in self._user_fields.items():
            field.value = state.user_value(name)
            field.disabled = state.is_user_busy
        self._user_role.value = state.user_role
        self._user_role.disabled = state.is_user_busy
        self._user_active_switch.value = state.user_active
        self._user_active_switch.disabled = state.is_user_busy
        self._user_new_button.disabled = state.is_user_busy
        self._user_save_button.disabled = not state.can_save_user
        self._user_save_button.content = (
            USER_SAVING_LABEL if state.is_user_busy else USER_SAVE_LABEL
        )
        self._user_toggle_button.disabled = not state.can_toggle_user
        selected = state.selected_user
        self._user_toggle_button.content = (
            USER_ACTIVATE_LABEL
            if selected is not None and not selected.is_active
            else USER_DEACTIVATE_LABEL
        )
        self._user_progress.visible = state.is_user_busy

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

    def _handle_choice_change(self, field: str) -> None:
        """Delegate a data bits/parity/stop bits/flow control selection."""
        self.coordinator.update_input(field, self._choices[field].value)

    def _handle_save(self, event: object | None = None) -> None:
        """Delegate the ``Simpan Pengaturan`` click to the coordinator."""
        self.coordinator.save_settings()

    def _handle_reload(self, event: object | None = None) -> None:
        """Delegate the ``Muat Ulang`` click to the coordinator."""
        self.coordinator.reload_settings()

    def _handle_toggle(self, name: str) -> None:
        """Delegate a hardware plugin switch to the coordinator."""
        self.coordinator.update_toggle(name, self._switches[name].value)

    def _handle_camera_change(self, name: str) -> None:
        """Delegate one camera form edit to the coordinator."""
        if name in self._camera_choices:
            self.coordinator.update_camera_input(
                name, self._camera_choices[name].value
            )
            return
        self.coordinator.update_camera_input(name, self._camera_fields[name].value)

    def _handle_camera_flag(self, name: str) -> None:
        """Delegate the ``enabled``/``preview`` switch of the editor."""
        self.coordinator.update_camera_flag(name, self._camera_switches[name].value)

    def _handle_camera_select(self, camera_id: int) -> None:
        """Delegate a camera list selection to the coordinator."""
        self.coordinator.select_camera(camera_id)

    def _handle_camera_new(self, event: object | None = None) -> None:
        """Delegate the ``Kamera Baru`` click to the coordinator."""
        self.coordinator.new_camera()

    def _handle_camera_save(self, event: object | None = None) -> None:
        """Delegate the ``Simpan Kamera`` click to the coordinator."""
        self.coordinator.save_camera()

    def _handle_camera_delete(self, event: object | None = None) -> None:
        """Delegate the ``Hapus Kamera`` click to the coordinator."""
        self.coordinator.delete_camera()

    def _handle_camera_test(self, event: object | None = None) -> None:
        """Delegate the ``Uji Koneksi`` click to the coordinator."""
        self.coordinator.test_camera_connection()

    def _handle_user_change(self, name: str) -> None:
        """Delegate one user form edit to the coordinator."""
        if name == FIELD_USER_ROLE:
            self.coordinator.update_user_input(name, self._user_role.value)
            return
        self.coordinator.update_user_input(name, self._user_fields[name].value)

    def _handle_user_active(self) -> None:
        """Delegate the ``Akun aktif`` switch of the editor."""
        self.coordinator.update_user_active(self._user_active_switch.value)

    def _handle_user_select(self, user_id: int) -> None:
        """Delegate an account list selection to the coordinator."""
        self.coordinator.select_user(user_id)

    def _handle_user_new(self, event: object | None = None) -> None:
        """Delegate the ``User Baru`` click to the coordinator."""
        self.coordinator.new_user()

    def _handle_user_save(self, event: object | None = None) -> None:
        """Delegate the ``Simpan User`` click to the coordinator."""
        self.coordinator.save_user()

    def _handle_user_toggle(self, event: object | None = None) -> None:
        """Delegate the ``Nonaktifkan``/``Aktifkan`` click."""
        self.coordinator.toggle_user_active()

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





