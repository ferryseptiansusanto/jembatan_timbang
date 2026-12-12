"""Integration tests for the Task 5.5.1 camera schema.

``cameras`` keeps one row per functional role and rejects out of range capture
parameters, while ``weighing_ticket_photos`` stores the five photos of a ticket
(``PLATE``/``LOAD`` in both stages plus the Surat Jalan document) and cascades
when the ticket is deleted.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import (
    Camera,
    CameraRole,
    CameraTrigger,
    PhotoRole,
    PhotoSource,
    PhotoStage,
    TicketPhoto,
    TicketStatus,
    WeighingTicket,
)

pytestmark = pytest.mark.integration


def _add_camera(
    db_session: Session,
    *,
    code: str = "CAM-PLAT",
    role: CameraRole = CameraRole.PLATE,
    **overrides: object,
) -> Camera:
    camera = Camera(
        code=code,
        name=f"Kamera {role.value}",
        role=role,
        **overrides,
    )
    db_session.add(camera)
    db_session.flush()
    return camera


def _add_ticket(db_session: Session, plate_number: str = "L1234AB") -> WeighingTicket:
    ticket = WeighingTicket(
        ticket_no=f"WB-20261211-{plate_number[-3:]}",
        plate_number=plate_number,
        status=TicketStatus.OPEN,
    )
    db_session.add(ticket)
    db_session.flush()
    return ticket


def test_camera_is_persisted_with_the_blueprint_defaults(db_session: Session) -> None:
    camera = _add_camera(db_session)
    db_session.expire_all()

    stored = db_session.scalars(select(Camera)).one()

    assert stored.id == camera.id
    assert stored.role is CameraRole.PLATE
    assert stored.trigger_stage is CameraTrigger.BOTH
    assert stored.is_enabled is False
    assert stored.show_preview is True
    assert stored.source is None
    assert stored.capture_width == 1280
    assert stored.capture_height == 720
    assert stored.jpeg_quality == 85
    assert stored.rotate_deg == 0
    assert stored.flip_horizontal is False
    assert stored.flip_vertical is False
    assert stored.timeout_s == Decimal("5.00")
    assert stored.created_at.tzinfo is not None


def test_each_role_can_only_be_configured_once(db_session: Session) -> None:
    _add_camera(db_session)
    db_session.add(
        Camera(code="CAM-PLAT-2", name="Kamera Kedua", role=CameraRole.PLATE)
    )

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert "uq_cameras_role" in str(excinfo.value)
    db_session.rollback()


def test_camera_code_is_unique(db_session: Session) -> None:
    _add_camera(db_session, code="CAM-PLAT", role=CameraRole.PLATE)
    db_session.add(Camera(code="CAM-PLAT", name="Kamera Lain", role=CameraRole.LOAD))

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert "uq_cameras_code" in str(excinfo.value)
    db_session.rollback()


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"jpeg_quality": 40}, "ck_cameras_jpeg_quality_range"),
        ({"jpeg_quality": 100}, "ck_cameras_jpeg_quality_range"),
        ({"rotate_deg": 45}, "ck_cameras_rotate_known"),
        ({"capture_width": 9000}, "ck_cameras_capture_width_range"),
        ({"capture_height": -1}, "ck_cameras_capture_height_range"),
        ({"timeout_s": Decimal("0.00")}, "ck_cameras_timeout_positive"),
    ],
)
def test_camera_rejects_out_of_range_capture_parameters(
    db_session: Session, overrides: dict[str, object], constraint: str
) -> None:
    db_session.add(
        Camera(
            code="CAM-UJI",
            name="Kamera Uji",
            role=CameraRole.LOAD,
            **overrides,
        )
    )

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert constraint in str(excinfo.value)
    db_session.rollback()


def _add_photo(
    db_session: Session,
    ticket: WeighingTicket,
    *,
    role: PhotoRole,
    stage: PhotoStage,
    source: PhotoSource,
    path: str,
    camera: Camera | None = None,
) -> TicketPhoto:
    photo = TicketPhoto(
        ticket_id=ticket.id,
        camera_id=camera.id if camera is not None else None,
        role=role,
        stage=stage,
        source=source,
        path=path,
    )
    db_session.add(photo)
    db_session.flush()
    return photo


def test_a_ticket_owns_the_five_blueprint_photos(db_session: Session) -> None:
    plate_camera = _add_camera(db_session, role=CameraRole.PLATE)
    load_camera = _add_camera(
        db_session, code="CAM-MUATAN", role=CameraRole.LOAD
    )
    ticket = _add_ticket(db_session)
    slots = (
        (PhotoRole.PLATE, PhotoStage.IN, PhotoSource.CAMERA, plate_camera),
        (PhotoRole.PLATE, PhotoStage.OUT, PhotoSource.CAMERA, plate_camera),
        (PhotoRole.LOAD, PhotoStage.IN, PhotoSource.CAMERA, load_camera),
        (PhotoRole.LOAD, PhotoStage.OUT, PhotoSource.CAMERA, load_camera),
        (PhotoRole.DO, PhotoStage.IN, PhotoSource.UPLOAD, None),
    )
    for role, stage, source, camera in slots:
        _add_photo(
            db_session,
            ticket,
            role=role,
            stage=stage,
            source=source,
            path=(
                f"2026/12/{ticket.ticket_no}_{role.value}_{stage.value}.jpg"
            ),
            camera=camera,
        )
    db_session.expire_all()

    stored = db_session.scalars(select(WeighingTicket)).one()
    photos = stored.photos

    assert len(photos) == 5
    assert {photo.role for photo in photos} == {
        PhotoRole.PLATE,
        PhotoRole.LOAD,
        PhotoRole.DO,
    }
    document = next(photo for photo in photos if photo.role is PhotoRole.DO)
    assert document.source is PhotoSource.UPLOAD
    assert document.camera_id is None
    assert document.captured_at.tzinfo is not None
    plate_out = next(
        photo
        for photo in photos
        if photo.role is PhotoRole.PLATE and photo.stage is PhotoStage.OUT
    )
    assert plate_out.camera is not None
    assert plate_out.camera.code == "CAM-PLAT"


def test_photo_slot_cannot_hold_two_files(db_session: Session) -> None:
    camera = _add_camera(db_session)
    ticket = _add_ticket(db_session)
    _add_photo(
        db_session,
        ticket,
        role=PhotoRole.PLATE,
        stage=PhotoStage.IN,
        source=PhotoSource.CAMERA,
        path="2026/12/WB-20261211-001_PLATE_IN.jpg",
        camera=camera,
    )
    db_session.add(
        TicketPhoto(
            ticket_id=ticket.id,
            role=PhotoRole.PLATE,
            stage=PhotoStage.IN,
            source=PhotoSource.CAMERA,
            path="2026/12/WB-20261211-001_PLATE_IN_retake.jpg",
        )
    )

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert "uq_weighing_ticket_photos_photo_slot" in str(excinfo.value)
    db_session.rollback()


def test_camera_and_uploaded_document_can_share_a_slot(
    db_session: Session,
) -> None:
    camera = _add_camera(db_session, code="CAM-SJ", role=CameraRole.DO)
    ticket = _add_ticket(db_session)

    _add_photo(
        db_session,
        ticket,
        role=PhotoRole.DO,
        stage=PhotoStage.IN,
        source=PhotoSource.CAMERA,
        path="2026/12/WB-20261211-001_DO_IN.jpg",
        camera=camera,
    )
    _add_photo(
        db_session,
        ticket,
        role=PhotoRole.DO,
        stage=PhotoStage.IN,
        source=PhotoSource.UPLOAD,
        path="2026/12/WB-20261211-001_DO_IN_scan.jpg",
    )

    count = db_session.scalar(select(func.count()).select_from(TicketPhoto))

    assert count == 2


def test_deleting_the_ticket_deletes_its_photos(db_session: Session) -> None:
    camera = _add_camera(db_session)
    ticket = _add_ticket(db_session)
    _add_photo(
        db_session,
        ticket,
        role=PhotoRole.PLATE,
        stage=PhotoStage.IN,
        source=PhotoSource.CAMERA,
        path="2026/12/WB-20261211-001_PLATE_IN.jpg",
        camera=camera,
    )

    db_session.delete(ticket)
    db_session.flush()

    remaining = db_session.scalar(select(func.count()).select_from(TicketPhoto))

    assert remaining == 0


def test_deleting_the_camera_keeps_the_photo(db_session: Session) -> None:
    camera = _add_camera(db_session)
    ticket = _add_ticket(db_session)
    _add_photo(
        db_session,
        ticket,
        role=PhotoRole.LOAD,
        stage=PhotoStage.OUT,
        source=PhotoSource.CAMERA,
        path="2026/12/WB-20261211-001_LOAD_OUT.jpg",
        camera=camera,
    )

    db_session.delete(camera)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(TicketPhoto)).one()

    assert stored.camera_id is None
    assert stored.role is PhotoRole.LOAD
    assert stored.path == "2026/12/WB-20261211-001_LOAD_OUT.jpg"


def test_photo_of_an_unknown_ticket_is_rejected(db_session: Session) -> None:
    db_session.add(
        TicketPhoto(
            ticket_id=999_999,
            role=PhotoRole.PLATE,
            stage=PhotoStage.IN,
            source=PhotoSource.CAMERA,
            path="2026/12/orphan.jpg",
        )
    )

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert "fk_weighing_ticket_photos_ticket_id_weighing_tickets" in str(
        excinfo.value
    )
    db_session.rollback()


def test_photo_of_an_unknown_camera_is_rejected(db_session: Session) -> None:
    ticket = _add_ticket(db_session)
    db_session.add(
        TicketPhoto(
            ticket_id=ticket.id,
            camera_id=999_999,
            role=PhotoRole.PLATE,
            stage=PhotoStage.IN,
            source=PhotoSource.CAMERA,
            path="2026/12/WB-20261211-001_PLATE_IN.jpg",
        )
    )

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert "fk_weighing_ticket_photos_camera_id_cameras" in str(excinfo.value)
    db_session.rollback()
