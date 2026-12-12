"""Coordinator wiring the two stage weighing screen (Task T3.2.1).

Responsibilities (``.cline/rules/02-architecture-mvvc.md`` and ``03-flet-ui.md``):

* register :meth:`WeighingCoordinator.open_weighing` as the ``Transaksi`` menu
  view and guard it with the role based menu permission,
* mirror the live scale snapshot of the shell onto
  :class:`modules.weighing.weighing_state.WeighingState` and repaint only when
  something changed,
* run every blocking call of ``WeighingLogic`` (database reads, ticket writes,
  photo copying) inside ``asyncio.to_thread`` so the single Flet thread never
  freezes,
* own the two dialogs of Task T3.3.1: the two layer tolerance decision
  (*Batal Muat*/``ZERO_NET`` versus Supervisor PIN override) and the ``VOID``
  cancellation with its mandatory reason and PIN,
* own the ``ft.FilePicker`` service used to pick the Surat Jalan photo: the file
  is copied into ``BASE_IMAGE_URL`` and only the relative path reaches the
  database (``20-1-app-blueprint.md``),
* drive the optional hardware plugins of Task T4.1.1 (CCTV snapshot, barrier
  gate, RFID/ANPR) through :class:`hardware.plugins.base.
  HardwarePluginManager`: the configuration is applied when the screen opens,
  the snapshot path is attached after a successful save, and every device
  failure only becomes a soft ``state.plugin_notice``
  (``20-3-weighbridge-hardware.md``),
* stop the refresh task and the plugins when the window closes,
* paint the optional CCTV preview of the weighing panel (Task 5.4.2 + J.2):
  one JPEG frame per role based camera (``PLATE``/``LOAD``/``DO``) per click or
  a one second refresh loop, taken through
  ``HardwarePluginManager.preview_frame`` (Flet 1.x cannot play RTSP/RTMP, so
  the panel shows the newest frame of every role instead of a video stream).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial
from typing import Any, Final

import flet as ft

from core import permissions
from core.app_coordinator import LOCKED_MENU_MESSAGE, LOCKED_MENU_TITLE, AppCoordinator
from core.exceptions import WeighbridgeError
from hardware.plugins.base import HardwarePluginManager, build_default_manager
from hardware.plugins.camera_spec import CameraSpec
from modules.weighing.weighing_logic import WeighingLogic
from modules.weighing.weighing_state import (
    CAMERA_PREVIEW_INTERVAL_S,
    CAMERA_PREVIEW_MIN_INTERVAL_S,
    FIELD_PLATE_NUMBER,
    PHOTO_EXTENSIONS,
    STAGE_IN,
    STAGE_LABELS,
    STAGE_OUT,
    VoidRequest,
    WeighingState,
)
from modules.weighing.weighing_view import WeighingView

logger = logging.getLogger(__name__)

__all__ = ["WeighingCoordinator"]

PHOTO_DIALOG_TITLE: Final = "Pilih Foto Surat Jalan"
REFERENCE_FAILED_MESSAGE: Final = (
    "Gagal memuat data relasi, material, dan konfigurasi timbangan. "
    "Periksa koneksi ke server."
)
QUEUE_FAILED_MESSAGE: Final = (
    "Gagal memuat antrean tiket OPEN. Periksa koneksi ke server."
)
SAVE_FAILED_MESSAGE: Final = (
    "Tiket gagal disimpan. Periksa kembali data yang dimasukkan."
)
CLOSE_FAILED_MESSAGE: Final = (
    "Tiket gagal ditutup. Periksa kembali berat dan PIN yang dimasukkan."
)
VOID_FAILED_MESSAGE: Final = (
    "Tiket gagal dibatalkan. Periksa kembali alasan dan PIN yang dimasukkan."
)
VOID_FORBIDDEN_TITLE: Final = "Akses Ditolak"
VOID_FORBIDDEN_MESSAGE: Final = (
    "Pembatalan tiket (VOID) hanya dapat dilakukan oleh Admin atau Supervisor."
)
VOID_TICKET_REQUIRED_MESSAGE: Final = (
    "Pilih tiket OPEN pada daftar antrean sebelum membatalkannya."
)
PHOTO_FAILED_MESSAGE: Final = (
    "Foto Surat Jalan gagal diproses. Silakan pilih ulang berkas foto."
)
PHOTO_PICKER_MISSING_MESSAGE: Final = (
    "Pemilih berkas foto tidak tersedia pada sistem ini."
)
PHOTO_DIALOG_FAILED_MESSAGE: Final = (
    "Dialog pemilih foto gagal dibuka. Coba lagi."
)
LIVE_INTERVAL_S: Final = 0.25

# --- Optional hardware plugin feedback (Task T4.1.1) -------------------------
SNAPSHOT_STORED_MESSAGE: Final = (
    "Snapshot {stage} tersimpan untuk kamera {roles}."
)
SNAPSHOT_REJECTED_MESSAGE: Final = (
    "Snapshot {stage} tidak dapat disimpan ke data tiket. "
    "Tiket tetap tersimpan."
)
GATE_OPENED_MESSAGE: Final = "Palang otomatis dibuka."
GATE_FAILED_MESSAGE: Final = (
    "Palang otomatis gagal dibuka. Buka palang secara manual."
)
PLATE_DETECTED_MESSAGE: Final = (
    "Plat nomor {plate} terisi otomatis dari pembaca RFID/ANPR."
)

# --- On screen CCTV preview (Task 5.4.2 + Task J.2) --------------------------
CAMERA_UNAVAILABLE_MESSAGE: Final = (
    "Pratinjau kamera belum tersedia. Aktifkan plugin CCTV dan kamera pada "
    "menu Settings."
)
CAMERA_PREVIEW_FAILED_MESSAGE: Final = (
    "Pratinjau kamera gagal diambil. Periksa koneksi kamera atau DVR."
)
CAMERA_CONFIG_FLAG: Final = "cctv_enabled"


class WeighingCoordinator:
    """Drives the Timbang 1 (``OPEN``) and Timbang 2 (``CLOSED``) cycle."""

    def __init__(
        self,
        app: AppCoordinator,
        *,
        state: WeighingState | None = None,
        logic: WeighingLogic | None = None,
        file_picker: Any | None = None,
        plugins: HardwarePluginManager | None = None,
        live_interval_s: float = LIVE_INTERVAL_S,
        camera_interval_s: float = CAMERA_PREVIEW_INTERVAL_S,
    ) -> None:
        self.app = app
        self.state = state if state is not None else WeighingState()
        self.logic = logic if logic is not None else WeighingLogic(self.state)
        self.plugins = (
            plugins if plugins is not None else build_default_manager()
        )
        self._file_picker = file_picker
        self.view = WeighingView(self.state, self)
        self.live_interval_s = live_interval_s
        self.camera_interval_s = max(
            float(camera_interval_s), CAMERA_PREVIEW_MIN_INTERVAL_S
        )
        self._live_running = False
        self._camera_running = False
        self._plugin_config: dict[str, object] | None = None
        self._camera_specs: tuple[CameraSpec, ...] = ()
        self._close_dialog_open = False
        self._void_dialog_open = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Register the ``Transaksi`` menu view and the close hook."""
        self.app.register_menu_view(permissions.MENU_TRANSAKSI, self.open_weighing)
        self.app.add_close_handler(self.handle_close)

    @property
    def file_picker(self) -> Any:
        """The ``ft.FilePicker`` service used by the Surat Jalan photo button.

        Built on first use: a Flet 1.x ``Service`` registers itself with the
        current page while it is constructed (``Page.services`` no longer
        exists), and a picker created inside an event handler is guaranteed to
        have a page context.
        """
        if self._file_picker is None:
            self._file_picker = ft.FilePicker()
        return self._file_picker

    @property
    def is_live_running(self) -> bool:
        """``True`` while the live refresh task is scheduled."""
        return self._live_running

    @property
    def is_camera_running(self) -> bool:
        """``True`` while the CCTV preview refresh loop is scheduled."""
        return self._camera_running

    # ------------------------------------------------------------------
    # Menu view
    # ------------------------------------------------------------------
    def open_weighing(self) -> ft.Control:
        """Build the weighing panel and load its reference data.

        The menu is guarded again here because the shell only disables the menu
        entry; a role change (lock screen) may happen while a shortcut fires.
        """
        if not self.app.state.can_open(permissions.MENU_TRANSAKSI):
            self.app.show_message(LOCKED_MENU_TITLE, LOCKED_MENU_MESSAGE)
            return ft.Container(expand=True)
        self.sync_session()
        self.sync_live()
        self.state.set_camera_stage(self.state.stage)
        self.sync_cameras()
        root = self.view.build_panel()
        self.start_live_sync()
        self._run_background(self.perform_initial_load)
        return root

    def sync_session(self) -> None:
        """Copy the signed in operator, role, and ``zero_band_kg``."""
        shell = self.app.state
        self.state.sync_session(
            shell.user_id,
            shell.user_full_name,
            shell.role_label,
        )
        self.logic.apply_session(shell.user_id, shell.user_role or None)

    def sync_live(self) -> None:
        """Mirror the live scale snapshot and repaint only when it changed."""
        shell = self.app.state
        before = self.state.signature()
        self.state.apply_scale(
            shell.weight_kg,
            stable=shell.weight_stable,
            status=shell.scale_status,
        )
        if self.state.is_stage_out:
            self.logic.update_live_preview()
        if self.state.signature() == before:
            return
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Reference data and queue
    # ------------------------------------------------------------------
    async def perform_initial_load(self) -> None:
        """Load the dropdown choices and the ``OPEN`` queue off the UI thread."""
        if self.state.is_busy:
            return
        self.state.is_busy = True
        self.state.clear_messages()
        self._refresh_ui()
        try:
            await asyncio.to_thread(self.logic.load_reference_data)
            await asyncio.to_thread(self.logic.refresh_open_tickets)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Data referensi penimbangan gagal dimuat: %s",
                exc.__class__.__name__,
            )
            self.state.error_message = str(exc) or REFERENCE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat data referensi")
            self.state.error_message = REFERENCE_FAILED_MESSAGE
        finally:
            self.state.is_busy = False
        await self.start_plugins()
        await self.perform_plate_detection()
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Optional hardware plugins (Task T4.1.1, ``20-3``)
    # ------------------------------------------------------------------
    async def start_plugins(self) -> None:
        """Read ``scale_configs``/``cameras`` and start the enabled devices.

        Called when the weighing screen opens. A missing configuration row, an
        empty ``cameras`` table, or a dead device never blocks the operator: the
        manager keeps that plugin disabled and logs the reason
        (``20-3-weighbridge-hardware.md``).
        """
        try:
            config = await asyncio.to_thread(self.logic.read_plugin_config)
            cameras = await asyncio.to_thread(self.logic.read_camera_specs)
            self._plugin_config = dict(config)
            self._camera_specs = tuple(cameras)
            active = await asyncio.to_thread(
                partial(
                    self.plugins.apply_config,
                    self._plugin_config,
                    cameras=self._camera_specs,
                )
            )
            await asyncio.to_thread(self.plugins.start)
        except Exception:  # noqa: BLE001 - optional devices never block a ticket
            logger.exception("Plugin perangkat keras gagal dijalankan")
            self._camera_specs = ()
            self.state.set_camera_available(False)
            self._refresh_ui()
            return
        self.state.set_camera_available(self._camera_enabled())
        self.sync_cameras()
        self._refresh_ui()
        logger.info(
            "Plugin perangkat keras aktif pada layar penimbangan: %s",
            ", ".join(active) or "(tidak ada)",
        )

    def _camera_enabled(self) -> bool:
        """``True`` when the CCTV plugin is on and a camera can be used."""
        if not self._plugin_config:
            return False
        if not bool(self._plugin_config.get(CAMERA_CONFIG_FLAG)):
            return False
        return any(spec.is_usable for spec in self._camera_specs)

    @property
    def camera_specs(self) -> tuple[CameraSpec, ...]:
        """Cameras configured for this station (``cameras`` table)."""
        return self._camera_specs

    def sync_cameras(self) -> None:
        """Publish the camera roles that fire at the active weighing stage.

        ``DO`` (Surat Jalan) usually only fires at Timbang 1, so the preview
        panel shows the cards of the current stage instead of every camera of
        the station.
        """
        if not self.state.camera_available:
            self.state.set_camera_roles(())
            return
        specs = self.plugins.cameras_for_stage(self.state.camera_stage)
        self.state.set_camera_roles(spec.role for spec in specs)

    def stop_plugins(self) -> None:
        """Stop every plugin (window close); shutdown stays best effort."""
        try:
            self.plugins.stop()
        except Exception:  # noqa: BLE001 - shutdown must never raise
            logger.exception("Plugin perangkat keras gagal dihentikan")

    async def perform_plate_detection(self) -> None:
        """Prefill the plate number from the RFID/ANPR reader."""
        if self.state.is_busy or self.state.is_stage_out:
            return
        if self.state.plate_number:
            return
        try:
            detected = await self.plugins.detect_plate()
        except Exception:  # noqa: BLE001 - an optional device is never fatal
            logger.exception("Pembacaan RFID/ANPR gagal dijalankan")
            return
        candidate = (detected or "").strip().upper()
        if not candidate:
            return
        try:
            self.state.set_field(FIELD_PLATE_NUMBER, candidate)
        except ValueError:
            logger.warning("Hasil pembacaan RFID/ANPR diabaikan: %s", candidate)
            return
        self.state.set_plugin_notice(
            PLATE_DETECTED_MESSAGE.format(plate=self.state.plate_number)
        )
        self._refresh_ui()

    async def _run_saved_plugins(
        self,
        stage: str,
        ticket_no: str,
        plate_number: str,
    ) -> None:
        """Snapshot the CCTV cameras and open the gate of a freshly saved ticket.

        Both steps are optional: when the devices are disabled nothing appears,
        and a failure only produces a soft ``state.plugin_notice``.
        """
        notices: list[str] = []
        snapshots = await self._capture_snapshots(stage, ticket_no, plate_number)
        if snapshots:
            await self._store_snapshots(stage, ticket_no, snapshots, notices)
        await self._open_gate(stage, ticket_no, plate_number, notices)
        if not notices:
            return
        self.state.set_plugin_notice(" ".join(notices))
        self._refresh_ui()

    async def _capture_snapshots(
        self,
        stage: str,
        ticket_no: str,
        plate_number: str,
    ) -> dict[str, str]:
        """Return ``{role: relative_path}`` of the cameras of ``stage``."""
        try:
            return await self.plugins.capture_snapshots(
                stage=stage,
                ticket_no=ticket_no,
                plate_number=plate_number,
            )
        except Exception:  # noqa: BLE001 - an optional device is never fatal
            logger.exception("Pengambilan snapshot CCTV gagal dijalankan")
            return {}

    async def _store_snapshots(
        self,
        stage: str,
        ticket_no: str,
        paths: dict[str, str],
        notices: list[str],
    ) -> None:
        """Attach the snapshot paths of ``stage`` to the saved ticket."""
        label = STAGE_LABELS.get(stage, stage)
        try:
            stored = await asyncio.to_thread(
                partial(
                    self.logic.attach_snapshots,
                    ticket_no,
                    paths,
                    stage=stage,
                )
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Path snapshot CCTV ditolak: %s", exc.__class__.__name__
            )
            notices.append(
                str(exc) or SNAPSHOT_REJECTED_MESSAGE.format(stage=label)
            )
            return
        except Exception:  # noqa: BLE001 - the ticket itself is already saved
            logger.exception("Kesalahan tak terduga saat menyimpan path CCTV")
            notices.append(SNAPSHOT_REJECTED_MESSAGE.format(stage=label))
            return
        if stored:
            notices.append(
                SNAPSHOT_STORED_MESSAGE.format(
                    stage=label, roles=", ".join(sorted(stored))
                )
            )
            return
        # ``_mutate()`` published a red message while the ticket is saved, so
        # the rejection is downgraded to the soft plugin notice.
        rejection = self.state.error_message or SNAPSHOT_REJECTED_MESSAGE.format(
            stage=label
        )
        self.state.error_message = ""
        notices.append(rejection)

    async def _open_gate(
        self,
        stage: str,
        ticket_no: str,
        plate_number: str,
        notices: list[str],
    ) -> None:
        """Ask the barrier gate to open once the ticket was saved."""
        try:
            outcome = await self.plugins.open_gate(
                stage=stage,
                ticket_no=ticket_no,
                plate_number=plate_number,
            )
        except Exception:  # noqa: BLE001 - an optional device is never fatal
            logger.exception("Barrier gate gagal dijalankan")
            notices.append(GATE_FAILED_MESSAGE)
            return
        if outcome.skipped:
            return
        notices.append(
            GATE_OPENED_MESSAGE if outcome.success else GATE_FAILED_MESSAGE
        )

    def _close_plate_number(self) -> str:
        """Return the plate of the ticket handled by Timbang 2."""
        request = self.state.close_request
        if request is not None:
            return request.plate_number
        row = self.state.selected_ticket
        if row is not None:
            return row.plate_number
        return ""

    def reload_open_tickets(self) -> None:
        """Reload the ``OPEN`` queue (``Muat Ulang`` button)."""
        if self.state.is_busy:
            return
        self._run_background(self.perform_refresh_queue)

    async def perform_refresh_queue(self) -> None:
        """Read the pending tickets in a worker thread."""
        if self.state.is_busy:
            return
        self.state.is_busy = True
        self.state.clear_messages()
        self._refresh_ui()
        try:
            await asyncio.to_thread(self.logic.refresh_open_tickets)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Antrean tiket OPEN gagal dimuat: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or QUEUE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat antrean tiket")
            self.state.error_message = QUEUE_FAILED_MESSAGE
        finally:
            self.state.is_busy = False
        self._refresh_ui()

    # ------------------------------------------------------------------
    # View events
    # ------------------------------------------------------------------
    def switch_stage(self, stage: str) -> None:
        """Move between Timbang 1 and Timbang 2."""
        try:
            self.state.switch_stage(stage)
        except ValueError:
            logger.warning("Tahap penimbangan tidak dikenal: %s", stage)
            return
        self.state.clear_messages()
        self.state.set_camera_stage(self.state.stage)
        self.sync_cameras()
        if self.state.is_stage_out:
            self.logic.update_live_preview()
            self._run_background(self.perform_refresh_queue)
        self._refresh_ui()
        if self.state.camera_auto:
            self.refresh_camera_preview()

    def update_field(self, name: str, value: str | None) -> None:
        """Store one form entry and refresh the live preview."""
        try:
            self.state.set_field(name, value)
        except ValueError:
            logger.warning("Kolom penimbangan tidak dikenal: %s", name)
            return
        if self.state.is_stage_out:
            self.logic.update_live_preview()
        self._refresh_ui()

    def select_ticket(self, raw_value: str | int | None) -> None:
        """Select the ``OPEN`` ticket handled by Timbang 2."""
        self.state.clear_messages()
        self.state.select_ticket(self._parse_ticket_id(raw_value))
        if self.state.is_stage_out:
            self.logic.update_live_preview()
        self._refresh_ui()

    def save(self) -> None:
        """Persist the active stage: Timbang 1 -> ``OPEN``, Timbang 2 -> done."""
        if self.state.is_busy:
            return
        if self.state.is_stage_out:
            self._run_background(self.perform_close_stage)
            return
        self._run_background(self.perform_save_stage)

    async def perform_save_stage(self) -> None:
        """Store Timbang 1 without blocking the Flet thread."""
        plate_number = self.state.plate_number
        ticket_no = await self._run_ticket_command(
            self.logic.register_stage_1,
            SAVE_FAILED_MESSAGE,
        )
        if not ticket_no:
            return
        await self._run_saved_plugins(STAGE_IN, ticket_no, plate_number)

    async def perform_close_stage(self) -> None:
        """Store Timbang 2 (``CLOSED``) without blocking the Flet thread."""
        await self._execute_close(self.logic.close_stage_2, SAVE_FAILED_MESSAGE)

    # ------------------------------------------------------------------
    # Two layer tolerance: Zero-Net versus Supervisor PIN (Task T3.3.1)
    # ------------------------------------------------------------------
    def close_as_zero_net(self) -> None:
        """Close the blocked Timbang 2 as *Batal Muat* (``ZERO_NET``)."""
        request = self.state.close_request
        if request is None or self.state.is_busy:
            return
        self._run_background(
            partial(self.perform_zero_net_close, request.ticket_id)
        )

    async def perform_zero_net_close(self, ticket_id: int) -> None:
        """Persist the ``ZERO_NET`` closure of the blocked ticket."""
        await self._execute_close(
            partial(self.logic.close_stage_2, ticket_id, zero_net=True),
            CLOSE_FAILED_MESSAGE,
        )

    def submit_override(self) -> None:
        """Retry the blocked closure with the typed Supervisor PIN."""
        request = self.state.close_request
        if request is None or self.state.is_busy:
            return
        self._run_background(
            partial(self.perform_override_close, request.ticket_id)
        )

    async def perform_override_close(self, ticket_id: int) -> None:
        """Persist the ``OPEN`` -> ``CLOSED`` override of the blocked ticket."""
        pin = self.state.pin_input
        await self._execute_close(
            partial(self.logic.close_stage_2, ticket_id, supervisor_pin=pin),
            CLOSE_FAILED_MESSAGE,
        )

    def cancel_close_decision(self) -> None:
        """Dismiss the tolerance dialog without touching the ticket."""
        if self.state.is_busy:
            return
        self.state.clear_close_decision()
        self._refresh_ui()
        self._sync_close_dialog()

    def update_pin(self, value: str | None) -> None:
        """Store one PIN keystroke of the active dialog."""
        self.state.set_pin_input(value)
        self._refresh_dialogs()

    # ------------------------------------------------------------------
    # VOID (pembatalan tiket + PIN Supervisor) - Task T3.3.1
    # ------------------------------------------------------------------
    def open_void_dialog(self) -> None:
        """Ask for the cancellation reason and the Supervisor PIN."""
        if self.state.is_busy:
            return
        if not permissions.can_void_ticket(self.app.state.user_role):
            self.app.show_message(VOID_FORBIDDEN_TITLE, VOID_FORBIDDEN_MESSAGE)
            return
        row = self.state.selected_ticket
        if row is None:
            self.state.error_message = VOID_TICKET_REQUIRED_MESSAGE
            self._refresh_ui()
            return
        self.state.clear_messages()
        self.state.begin_void(
            VoidRequest(
                ticket_id=row.ticket_id,
                ticket_no=row.ticket_no,
                plate_number=row.plate_number,
            )
        )
        self._refresh_ui()
        self._sync_void_dialog()

    def update_void_reason(self, value: str | None) -> None:
        """Store one reason keystroke of the ``VOID`` dialog."""
        self.state.set_void_reason(value)
        self._refresh_dialogs()

    def cancel_void(self) -> None:
        """Dismiss the ``VOID`` dialog without cancelling the ticket."""
        if self.state.is_busy:
            return
        self.state.clear_void()
        self._refresh_ui()
        self._sync_void_dialog()

    def submit_void(self) -> None:
        """Run the cancellation after the dialog submission."""
        if self.state.void_request is None or self.state.is_busy:
            return
        self._run_background(self.perform_void)

    async def perform_void(self) -> None:
        """Cancel the selected ticket without blocking the Flet thread."""
        request = self.state.void_request
        if request is None or self.state.is_busy:
            return
        self.state.is_busy = True
        self.state.clear_messages()
        self.state.set_dialog_error("")
        self._refresh_ui()
        self._refresh_dialogs()
        try:
            await asyncio.to_thread(
                self.logic.void_ticket,
                request.ticket_id,
                reason=self.state.void_reason,
                supervisor_pin=self.state.pin_input,
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Pembatalan tiket ditolak: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or VOID_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat membatalkan tiket")
            self.state.error_message = VOID_FAILED_MESSAGE
        finally:
            self.state.is_busy = False
        if self.state.void_request is not None:
            if not self.state.dialog_error:
                self.state.set_dialog_error(self.state.error_message)
        elif not self.state.success_message and not self.state.error_message:
            self.state.error_message = VOID_FAILED_MESSAGE
        self._refresh_ui()
        self._sync_void_dialog()

    # ------------------------------------------------------------------
    # Surat Jalan photo
    # ------------------------------------------------------------------
    def pick_photo(self) -> None:
        """Open the file dialog and store the picked Surat Jalan photo."""
        if self.state.is_busy or self.state.is_stage_out:
            return
        self._run_background(self.perform_pick_photo)

    async def perform_pick_photo(self) -> None:
        """Ask for a file and copy it into ``BASE_IMAGE_URL`` off the thread."""
        if self.state.is_busy or self.state.is_stage_out:
            return
        source_path = await self._ask_photo_path()
        if not source_path:
            return
        self.state.is_busy = True
        self.state.clear_messages()
        self._refresh_ui()
        try:
            await asyncio.to_thread(self.logic.store_photo, source_path)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Foto Surat Jalan ditolak: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or PHOTO_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menyimpan foto")
            self.state.error_message = PHOTO_FAILED_MESSAGE
        finally:
            self.state.is_busy = False
        self._refresh_ui()

    async def _ask_photo_path(self) -> str:
        """Return the picked path, or ``""`` when the dialog was cancelled."""
        pick_files = getattr(self.file_picker, "pick_files", None)
        if not callable(pick_files):
            logger.warning("FilePicker tidak mendukung pick_files")
            self.state.error_message = PHOTO_PICKER_MISSING_MESSAGE
            self._refresh_ui()
            return ""
        try:
            picked = await pick_files(
                dialog_title=PHOTO_DIALOG_TITLE,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=[
                    extension.lstrip(".") for extension in PHOTO_EXTENSIONS
                ],
                allow_multiple=False,
            )
        except Exception:  # noqa: BLE001 - a broken dialog must not crash
            logger.exception("Dialog pemilih foto gagal dibuka")
            self.state.error_message = PHOTO_DIALOG_FAILED_MESSAGE
            self._refresh_ui()
            return ""
        for file in picked or []:
            path = getattr(file, "path", None)
            if path:
                return str(path)
        return ""

    # ------------------------------------------------------------------
    # On screen CCTV preview (Task 5.4.2)
    # ------------------------------------------------------------------
    def refresh_camera_preview(self) -> None:
        """Event entry: grab one preview frame per role without blocking."""
        self._run_background(self.perform_camera_preview)

    async def perform_camera_preview(self) -> None:
        """Paint the newest frame of every camera role of the active stage.

        The grabs run in a worker thread through the plugin manager, so the
        single Flet thread keeps responding. A dead camera only fills its own
        ``state.camera_errors`` entry: the ticket form and
        ``state.error_message`` stay untouched (``20-3-weighbridge-hardware.md``).
        """
        if self.state.camera_busy:
            return
        if not self.state.camera_available:
            return
        if self.state.is_busy or not self.state.camera_roles:
            return
        before = self.state.signature()
        self.state.camera_busy = True
        try:
            for role in self.state.camera_roles:
                await self._capture_preview(role)
        finally:
            self.state.camera_busy = False
        if self.state.signature() != before:
            self._refresh_ui()

    async def _capture_preview(self, role: str) -> None:
        """Store one preview frame of ``role`` (or its soft error)."""
        try:
            payload = await self.plugins.preview_frame(
                stage=self.state.camera_stage,
                role=role,
            )
        except Exception:  # noqa: BLE001 - a preview never fails a ticket
            logger.exception("Pratinjau kamera CCTV gagal diambil")
            payload = b""
        if payload:
            self.state.apply_camera_frame(role, payload, datetime.now())
            return
        self.state.set_camera_error(role, CAMERA_PREVIEW_FAILED_MESSAGE)

    def set_camera_auto(self, enabled: bool) -> None:
        """Turn the automatic preview refresh on or off from the switch."""
        self.state.set_camera_auto(enabled)
        if self.state.camera_auto:
            self.start_camera_sync()
            self.refresh_camera_preview()
        else:
            self.stop_camera_sync()
        self._refresh_ui()

    def start_camera_sync(self) -> None:
        """Schedule the preview refresh loop when it is not running yet."""
        if self._camera_running or not self.state.camera_available:
            return
        self._camera_running = True
        self._run_background(self._camera_loop)

    def stop_camera_sync(self) -> None:
        """Stop the preview refresh loop (idempotent)."""
        self._camera_running = False
        self.state.set_camera_auto(False)

    async def _camera_loop(self) -> None:
        """Refresh the preview frame every ``camera_interval_s`` seconds."""
        try:
            while self._camera_running and not self.app.is_closing:
                await asyncio.sleep(self.camera_interval_s)
                if not self._camera_running:
                    break
                if self.state.needs_close_decision:
                    continue
                if self.state.needs_void_decision:
                    continue
                await self.perform_camera_preview()
        except asyncio.CancelledError:
            raise
        finally:
            self._camera_running = False

    # ------------------------------------------------------------------
    # Live refresh task
    # ------------------------------------------------------------------
    def start_live_sync(self) -> None:
        """Schedule the polling task that keeps the indicator current."""
        if self._live_running:
            return
        run_task = getattr(self.app.page, "run_task", None)
        if not callable(run_task):
            logger.warning(
                "page.run_task tidak tersedia; sinkronisasi timbangan dilewati"
            )
            return
        self._live_running = True
        run_task(self._live_loop)

    def stop_live_sync(self) -> None:
        """Stop the polling task (idempotent)."""
        self._live_running = False

    async def _live_loop(self) -> None:
        """Mirror the weight every ``live_interval_s`` seconds."""
        try:
            while self._live_running and not self.app.is_closing:
                self.sync_live()
                await asyncio.sleep(self.live_interval_s)
        except asyncio.CancelledError:
            logger.info("Task sinkronisasi penimbangan dibatalkan")
            raise
        finally:
            self._live_running = False

    def handle_close(self) -> None:
        """Stop the polling task, the preview loop, and the plugins."""
        self.stop_live_sync()
        self.stop_camera_sync()
        self.stop_plugins()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_ticket_id(raw_value: str | int | None) -> int | None:
        """Convert a dropdown key into a ticket primary key."""
        if raw_value is None or isinstance(raw_value, int):
            return raw_value
        text = str(raw_value).strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            logger.warning("Kunci tiket OPEN tidak valid: %s", text)
            return None

    async def _run_ticket_command(
        self,
        command: Callable[[], Any],
        fallback_message: str,
    ) -> str:
        """Execute ``command`` in a thread and publish its outcome.

        Returns the ticket number produced by the command, or ``""`` when the
        ticket was rejected (the red message is already published).
        """
        if self.state.is_busy:
            return ""
        self.state.is_busy = True
        self.state.clear_messages()
        self._refresh_ui()
        rejected = False
        try:
            result = await asyncio.to_thread(command)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Perintah tiket ditolak: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or fallback_message
            rejected = True
            result = None
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menyimpan tiket")
            self.state.error_message = fallback_message
            rejected = True
            result = None
        finally:
            self.state.is_busy = False
        if rejected:
            self._refresh_ui()
            return ""
        if result is not None:
            self._refresh_ui()
            return str(result)
        if not self.state.error_message and not self.state.success_message:
            self.state.error_message = fallback_message
        self._refresh_ui()
        return ""

    async def _execute_close(
        self,
        command: Callable[[], Any],
        fallback_message: str,
    ) -> None:
        """Run a Timbang 2 command and show or dismiss the tolerance dialog."""
        if self.state.is_busy:
            return
        plate_number = self._close_plate_number()
        self.state.is_busy = True
        self.state.clear_messages()
        self.state.set_dialog_error("")
        self._refresh_ui()
        self._refresh_dialogs()
        rejected = False
        try:
            await asyncio.to_thread(command)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Penutupan tiket ditolak: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or fallback_message
            rejected = True
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menutup tiket")
            self.state.error_message = fallback_message
            rejected = True
        finally:
            self.state.is_busy = False
        if self.state.needs_close_decision:
            if not self.state.dialog_error:
                self.state.set_dialog_error(self.state.error_message)
        elif not rejected and not self.state.error_message:
            if not self.state.success_message:
                self.state.error_message = fallback_message
        self._refresh_ui()
        self._sync_close_dialog()
        if rejected or self.state.error_message:
            return
        if not self.state.success_message or not self.state.last_ticket_no:
            return
        await self._run_saved_plugins(
            STAGE_OUT,
            self.state.last_ticket_no,
            plate_number,
        )

    def _refresh_dialogs(self) -> None:
        """Repaint whichever weighing dialog is currently open."""
        if self._close_dialog_open:
            self.view.refresh_close_dialog()
            self.app.page.update()
            return
        if self._void_dialog_open:
            self.view.refresh_void_dialog()
            self.app.page.update()

    def _sync_close_dialog(self) -> None:
        """Show, refresh, or dismiss the Zero-Net / Supervisor dialog."""
        if not self.state.needs_close_decision:
            if self._close_dialog_open:
                self._pop_dialog()
                self._close_dialog_open = False
            return
        if self._close_dialog_open:
            self.view.refresh_close_dialog()
            self.app.page.update()
            return
        self.app.page.show_dialog(self.view.build_close_dialog())
        self._close_dialog_open = True

    def _sync_void_dialog(self) -> None:
        """Show, refresh, or dismiss the ``VOID`` reason + PIN dialog."""
        if not self.state.needs_void_decision:
            if self._void_dialog_open:
                self._pop_dialog()
                self._void_dialog_open = False
            return
        if self._void_dialog_open:
            self.view.refresh_void_dialog()
            self.app.page.update()
            return
        self.app.page.show_dialog(self.view.build_void_dialog())
        self._void_dialog_open = True

    def _pop_dialog(self) -> None:
        """Pop the active dialog from the page when the host supports it."""
        pop_dialog = getattr(self.app.page, "pop_dialog", None)
        if callable(pop_dialog):
            pop_dialog()

    def _refresh_ui(self) -> None:
        """Repaint the weighing panel when it is already mounted."""
        if self.view.root is None:
            return
        self.view.refresh()
        self.app.page.update()

    def _run_background(self, handler: Callable[[], Awaitable[None]]) -> None:
        """Schedule ``handler`` on the Flet task runner (or run it directly)."""
        run_task = getattr(self.app.page, "run_task", None)
        if callable(run_task):
            run_task(handler)
            return
        asyncio.run(handler())  # pragma: no cover - host without task support

