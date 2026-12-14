"""
Programas de inspección por producto modelo.

Un programa reúne lo que necesita una línea: la foto del producto modelo, las
fotos de producto bueno para calibrar, la ROI, el umbral y la cámara. Al
guardarlo se procesan sus fotos una sola vez (prototipo y calibración) y se
reutilizan en cada inspección. Si cambia el modelo de similitud o la ROI, se
vuelven a procesar desde las fotos guardadas.

Las funciones reciben la sesión de base de datos desde afuera y nunca hacen
commit: quien abrió la sesión decide (ver app/db/session.py).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import InspectionProgram, InspectionProgramImage, ProgramImageKind
from app.db.repositories import InspectionProgramRepository
from app.services import similarity_service as similarity_module
from app.services.image_service import ImageInputError, decode_image
from app.services.roi_resolver import resolve_roi_absolute
from app.services.similarity_service import (
    DEFAULT_THRESHOLD_PERCENT,
    MAX_GOOD_SAMPLES,
    Calibration,
    ReferenceProfile,
    SimilarityResult,
    SimilarityService,
)

Roi = tuple[int, int, int, int]


class ProgramNotFoundError(LookupError):
    code = "PROGRAM_NOT_FOUND"


class NoActiveProgramError(LookupError):
    code = "NO_ACTIVE_PROGRAM"


class ProgramNameTakenError(ValueError):
    code = "PROGRAM_NAME_TAKEN"


@dataclass(frozen=True)
class UploadedImage:
    data: bytes
    content_type: Optional[str] = None


_UNSET = object()


def _similarity() -> SimilarityService:
    # Se lee del módulo en cada uso para que las pruebas puedan reemplazarlo
    return similarity_module.similarity_service


def _decode(upload: UploadedImage) -> np.ndarray:
    return decode_image(upload.data)


def _crop(image: np.ndarray, roi: Optional[Roi]) -> np.ndarray:
    if roi is None:
        return image
    cropped, _, _ = resolve_roi_absolute(image, *roi)
    return cropped


def _new_image(kind: ProgramImageKind, position: int, upload: UploadedImage, image: np.ndarray) -> InspectionProgramImage:
    content_type = upload.content_type or ""
    if not content_type.startswith("image/"):
        content_type = "application/octet-stream"
    height, width = image.shape[:2]
    return InspectionProgramImage(
        kind=kind,
        position=position,
        content_type=content_type[:50],
        width=int(width),
        height=int(height),
        sha256=hashlib.sha256(upload.data).hexdigest(),
        data=upload.data,
    )


def _validate_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        raise ImageInputError("El programa necesita un nombre.")
    if len(cleaned) > 100:
        raise ImageInputError("El nombre del programa admite hasta 100 caracteres.")
    return cleaned


def _validate_camera(camera_id: str) -> str:
    cleaned = (camera_id or "").strip()
    if not cleaned or len(cleaned) > 64:
        raise ImageInputError("camera_id debe tener entre 1 y 64 caracteres.")
    return cleaned


def _validate_goods(goods: Sequence[UploadedImage]) -> None:
    if len(goods) > MAX_GOOD_SAMPLES:
        raise ImageInputError(f"Se permiten como máximo {MAX_GOOD_SAMPLES} fotos de producto bueno.")


def profile_of(program: InspectionProgram) -> ReferenceProfile:
    """Prototipo y calibración guardados en el programa."""
    prototype = np.frombuffer(program.prototype, dtype=np.float32)
    calibration = Calibration(
        good_mean=float(program.calib_good_mean),
        floor=float(program.calib_floor),
        samples=int(program.calib_samples),
    )
    return ReferenceProfile(prototype=prototype, calibration=calibration)


def _process_images(
    program: InspectionProgram,
    reference: np.ndarray,
    goods: Sequence[np.ndarray],
) -> None:
    """Calcula y guarda el prototipo y la calibración con la ROI del programa."""
    service = _similarity()
    roi = program.roi
    profile = service.build_profile(_crop(reference, roi), [_crop(g, roi) for g in goods])
    program.prototype = np.asarray(profile.prototype, dtype=np.float32).tobytes()
    program.calib_good_mean = profile.calibration.good_mean
    program.calib_floor = profile.calibration.floor
    program.calib_samples = profile.calibration.samples
    program.model_id = service.model_id


def _reprocess_from_stored(program: InspectionProgram) -> None:
    reference = program.reference_image
    if reference is None:
        raise ImageInputError("El programa no tiene foto del producto modelo.")
    _process_images(
        program,
        decode_image(reference.data),
        [decode_image(image.data) for image in program.good_images],
    )


def ensure_profile(program: InspectionProgram) -> ReferenceProfile:
    """
    Producto modelo procesado del programa, listo para comparar.

    Vuelve a procesar las fotos si faltan datos o si cambió el modelo de
    similitud; el cambio queda en la sesión y se guarda con su commit.
    """
    if program.prototype is None or program.model_id != _similarity().model_id:
        _reprocess_from_stored(program)
    return profile_of(program)


# ── Consultas ─────────────────────────────────────────────────────────────────

def list_programs(session: Session) -> list[InspectionProgram]:
    return InspectionProgramRepository(session).list_by_name()


def get_program(session: Session, program_id: str) -> InspectionProgram:
    program = InspectionProgramRepository(session).get(program_id)
    if program is None:
        raise ProgramNotFoundError(f"No existe el programa de inspección '{program_id}'.")
    return program


def get_active_program(session: Session) -> InspectionProgram:
    program = InspectionProgramRepository(session).get_active()
    if program is None:
        raise NoActiveProgramError("No hay un programa de inspección activo.")
    return program


def get_image(session: Session, program_id: str, image_id: str) -> InspectionProgramImage:
    program = get_program(session, program_id)
    image = next((i for i in program.images if i.id == image_id), None)
    if image is None:
        raise ProgramNotFoundError(f"El programa no tiene la imagen '{image_id}'.")
    return image


# ── Cambios ───────────────────────────────────────────────────────────────────

def _check_name_free(repo: InspectionProgramRepository, name: str, own_id: Optional[str] = None) -> None:
    existing = repo.get_by_name(name)
    if existing is not None and existing.id != own_id:
        raise ProgramNameTakenError(f"Ya existe un programa llamado '{name}'.")


def _flush(session: Session) -> None:
    try:
        session.flush()
    except IntegrityError as exc:
        # Carrera entre dos peticiones con el mismo nombre
        raise ProgramNameTakenError("Ya existe un programa con ese nombre.") from exc


def create_program(
    session: Session,
    *,
    name: str,
    reference: UploadedImage,
    good_samples: Sequence[UploadedImage] = (),
    camera_id: str = "0",
    threshold_percent: float = DEFAULT_THRESHOLD_PERCENT,
    roi: Optional[Roi] = None,
) -> InspectionProgram:
    repo = InspectionProgramRepository(session)
    name = _validate_name(name)
    _check_name_free(repo, name)
    _validate_goods(good_samples)

    reference_image = _decode(reference)
    good_images = [_decode(g) for g in good_samples]

    program = InspectionProgram(
        name=name,
        camera_id=_validate_camera(camera_id),
        threshold_percent=float(threshold_percent),
    )
    _set_roi(program, roi)
    program.images = [_new_image(ProgramImageKind.REFERENCE, 0, reference, reference_image)] + [
        _new_image(ProgramImageKind.GOOD, i, upload, image)
        for i, (upload, image) in enumerate(zip(good_samples, good_images))
    ]
    _process_images(program, reference_image, good_images)
    session.add(program)
    _flush(session)
    return program


def _set_roi(program: InspectionProgram, roi: Optional[Roi]) -> None:
    if roi is None:
        program.roi_x1 = program.roi_y1 = program.roi_x2 = program.roi_y2 = None
        return
    x1, y1, x2, y2 = (int(v) for v in roi)
    if x1 < 0 or y1 < 0 or x2 <= x1 or y2 <= y1:
        raise ImageInputError("La ROI debe cumplir 0 <= x1 < x2 y 0 <= y1 < y2.")
    program.roi_x1, program.roi_y1, program.roi_x2, program.roi_y2 = x1, y1, x2, y2


def update_program(
    session: Session,
    program_id: str,
    *,
    name: object = _UNSET,
    camera_id: object = _UNSET,
    threshold_percent: object = _UNSET,
    roi: object = _UNSET,
) -> InspectionProgram:
    """Cambia los datos del programa. Si cambia la ROI, se reprocesan las fotos."""
    repo = InspectionProgramRepository(session)
    program = get_program(session, program_id)
    if name is not _UNSET:
        cleaned = _validate_name(name)  # type: ignore[arg-type]
        _check_name_free(repo, cleaned, own_id=program.id)
        program.name = cleaned
    if camera_id is not _UNSET:
        program.camera_id = _validate_camera(camera_id)  # type: ignore[arg-type]
    if threshold_percent is not _UNSET:
        value = float(threshold_percent)  # type: ignore[arg-type]
        if not 0.0 <= value <= 100.0:
            raise ImageInputError("El umbral debe estar entre 0 y 100.")
        program.threshold_percent = value
    if roi is not _UNSET and roi != program.roi:
        _set_roi(program, roi)  # type: ignore[arg-type]
        _reprocess_from_stored(program)
    _flush(session)
    return program


def replace_images(
    session: Session,
    program_id: str,
    *,
    reference: UploadedImage,
    good_samples: Sequence[UploadedImage] = (),
) -> InspectionProgram:
    """Reemplaza la foto del producto modelo y las fotos buenas, y recalibra."""
    program = get_program(session, program_id)
    _validate_goods(good_samples)
    reference_image = _decode(reference)
    good_images = [_decode(g) for g in good_samples]

    program.images.clear()
    session.flush()  # borra las fotos viejas antes de insertar posiciones repetidas
    program.images.extend(
        [_new_image(ProgramImageKind.REFERENCE, 0, reference, reference_image)]
        + [
            _new_image(ProgramImageKind.GOOD, i, upload, image)
            for i, (upload, image) in enumerate(zip(good_samples, good_images))
        ]
    )
    _process_images(program, reference_image, good_images)
    _flush(session)
    return program


def add_good_sample(session: Session, program_id: str, image: UploadedImage) -> InspectionProgram:
    """
    Agrega una foto de producto bueno (p. ej. capturada desde la cámara) y recalibra.

    La ROI del programa se aplica igual que a las demás fotos.
    """
    program = get_program(session, program_id)
    goods = program.good_images
    _validate_goods([*goods, image])
    decoded = _decode(image)
    next_position = max((g.position for g in goods), default=-1) + 1
    program.images.append(_new_image(ProgramImageKind.GOOD, next_position, image, decoded))
    _reprocess_from_stored(program)
    _flush(session)
    return program


def activate_program(session: Session, program_id: str) -> InspectionProgram:
    repo = InspectionProgramRepository(session)
    program = get_program(session, program_id)
    if not program.is_active:
        repo.deactivate_all()
        program.is_active = True
        _flush(session)
    return program


def deactivate_program(session: Session, program_id: str) -> InspectionProgram:
    program = get_program(session, program_id)
    program.is_active = False
    _flush(session)
    return program


def delete_program(session: Session, program_id: str) -> None:
    repo = InspectionProgramRepository(session)
    repo.delete(get_program(session, program_id))


# ── Inspección ────────────────────────────────────────────────────────────────

def inspect_image(session: Session, program: InspectionProgram, image: UploadedImage) -> SimilarityResult:
    """Compara una imagen contra el producto modelo del programa, con su ROI y umbral."""
    profile = ensure_profile(program)
    target = _crop(_decode(image), program.roi)
    return _similarity().compare_with_profile(target, profile, program.threshold_percent)
