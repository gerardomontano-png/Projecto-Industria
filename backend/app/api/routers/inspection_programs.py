"""
Programas de inspección por producto modelo (golden sample).

Un programa guarda la foto del producto modelo, las fotos de producto bueno
para calibrar, la ROI, el umbral y la cámara de una línea. Solo uno puede
estar activo: es el que usará la inspección en vivo.

Las subidas quedan bajo el límite de MaxBodySizeMiddleware (ver app/main.py).
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.http_errors import to_http_error
from app.db.models import InspectionProgram
from app.db.session import get_session
from app.services import inspection_program_service as programs
from app.services.image_service import ImageInputError
from app.services.inspection_program_service import (
    NoActiveProgramError,
    ProgramNameTakenError,
    ProgramNotFoundError,
    UploadedImage,
)
from app.services.similarity_service import DEFAULT_THRESHOLD_PERCENT, MAX_GOOD_SAMPLES

router = APIRouter(prefix="/inspection-programs", tags=["inspection-programs"])


# ── Errores y respuestas ──────────────────────────────────────────────────────

def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (ProgramNotFoundError, NoActiveProgramError)):
        return HTTPException(status_code=404, detail={"error": exc.code, "message": str(exc)})
    if isinstance(exc, ProgramNameTakenError):
        return HTTPException(status_code=409, detail={"error": exc.code, "message": str(exc)})
    if isinstance(exc, HTTPException):
        return exc
    return to_http_error(exc)


def _image_url(program: InspectionProgram, image_id: str) -> str:
    return f"/inspection-programs/{program.id}/images/{image_id}"


def _serialize(program: InspectionProgram) -> dict:
    return {
        "id": program.id,
        "name": program.name,
        "camera_id": program.camera_id,
        "method": program.method.value,
        "threshold_percent": program.threshold_percent,
        "roi": list(program.roi) if program.roi else None,
        "is_active": program.is_active,
        "model_id": program.model_id,
        "calibration": {
            "calibrated": program.calib_samples > 0,
            "samples": program.calib_samples,
            "good_mean": None if program.calib_good_mean is None else round(program.calib_good_mean, 4),
            "floor": None if program.calib_floor is None else round(program.calib_floor, 4),
        },
        "images": [
            {
                "id": image.id,
                "kind": image.kind.value,
                "position": image.position,
                "width": image.width,
                "height": image.height,
                "content_type": image.content_type,
                "url": _image_url(program, image.id),
            }
            for image in program.images
        ],
        "created_at": program.created_at.isoformat(),
        "updated_at": program.updated_at.isoformat(),
    }


def _roi_from(x1, y1, x2, y2) -> Optional[tuple[int, int, int, int]]:
    values = (x1, y1, x2, y2)
    if all(v is None for v in values):
        return None
    if any(v is None for v in values):
        raise ImageInputError("Para la ROI se requieren x1, y1, x2 y y2.")
    return tuple(int(v) for v in values)  # type: ignore[return-value]


async def _uploaded(upload: UploadFile) -> UploadedImage:
    return UploadedImage(data=await upload.read(), content_type=upload.content_type)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("", summary="Listar programas de inspección")
def list_programs(session: Session = Depends(get_session)) -> list[dict]:
    return [_serialize(p) for p in programs.list_programs(session)]


@router.post("", status_code=201, summary="Crear un programa de inspección")
async def create_program(
    name: str = Form(..., description="Nombre del programa, único."),
    reference_image: UploadFile = File(..., description="Foto del producto modelo."),
    good_samples: list[UploadFile] = File(
        default=[], description=f"Fotos de producto bueno para calibrar (máx. {MAX_GOOD_SAMPLES})."
    ),
    camera_id: str = Form(default="0"),
    threshold_percent: float = Form(default=DEFAULT_THRESHOLD_PERCENT, ge=0.0, le=100.0),
    x1: Optional[int] = Form(default=None),
    y1: Optional[int] = Form(default=None),
    x2: Optional[int] = Form(default=None),
    y2: Optional[int] = Form(default=None),
    session: Session = Depends(get_session),
) -> dict:
    try:
        program = programs.create_program(
            session,
            name=name,
            reference=await _uploaded(reference_image),
            good_samples=[await _uploaded(g) for g in good_samples],
            camera_id=camera_id,
            threshold_percent=threshold_percent,
            roi=_roi_from(x1, y1, x2, y2),
        )
        return _serialize(program)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/active", summary="Programa activo")
def get_active(session: Session = Depends(get_session)) -> dict:
    try:
        return _serialize(programs.get_active_program(session))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/active/inspect", summary="Inspeccionar una imagen con el programa activo")
async def inspect_with_active(
    image: UploadFile = File(..., description="Imagen a inspeccionar."),
    session: Session = Depends(get_session),
) -> dict:
    try:
        program = programs.get_active_program(session)
        result = programs.inspect_image(session, program, await _uploaded(image))
        return {**result.to_dict(), "program_id": program.id, "roi": list(program.roi) if program.roi else None}
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/{program_id}", summary="Ver un programa")
def get_program(program_id: str, session: Session = Depends(get_session)) -> dict:
    try:
        return _serialize(programs.get_program(session, program_id))
    except Exception as exc:
        raise _http_error(exc) from exc


class RoiBody(BaseModel):
    x1: int = Field(ge=0)
    y1: int = Field(ge=0)
    x2: int = Field(gt=0)
    y2: int = Field(gt=0)


class ProgramUpdate(BaseModel):
    name: Optional[str] = None
    camera_id: Optional[str] = None
    threshold_percent: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    # null quita la ROI; omitirla la deja igual
    roi: Optional[RoiBody] = None


@router.patch("/{program_id}", summary="Editar nombre, cámara, umbral o ROI")
def update_program(
    program_id: str, body: ProgramUpdate, session: Session = Depends(get_session)
) -> dict:
    try:
        changes: dict = {}
        for field in ("name", "camera_id", "threshold_percent"):
            if field in body.model_fields_set and getattr(body, field) is not None:
                changes[field] = getattr(body, field)
        if "roi" in body.model_fields_set:
            changes["roi"] = (
                None if body.roi is None else (body.roi.x1, body.roi.y1, body.roi.x2, body.roi.y2)
            )
        return _serialize(programs.update_program(session, program_id, **changes))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/{program_id}/images", summary="Reemplazar fotos y recalibrar")
async def replace_images(
    program_id: str,
    reference_image: UploadFile = File(...),
    good_samples: list[UploadFile] = File(default=[]),
    session: Session = Depends(get_session),
) -> dict:
    try:
        program = programs.replace_images(
            session,
            program_id,
            reference=await _uploaded(reference_image),
            good_samples=[await _uploaded(g) for g in good_samples],
        )
        return _serialize(program)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/{program_id}/good-samples", summary="Agregar una foto de producto bueno y recalibrar")
async def add_good_sample(
    program_id: str,
    image: UploadFile = File(..., description="Foto de producto bueno, p. ej. capturada de la cámara."),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return _serialize(programs.add_good_sample(session, program_id, await _uploaded(image)))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/{program_id}/images/{image_id}", summary="Descargar una foto del programa")
def get_image(program_id: str, image_id: str, session: Session = Depends(get_session)) -> Response:
    try:
        image = programs.get_image(session, program_id, image_id)
        return Response(
            content=image.data,
            media_type=image.content_type,
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"},
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/{program_id}/activate", summary="Activar (desactiva el activo anterior)")
def activate(program_id: str, session: Session = Depends(get_session)) -> dict:
    try:
        return _serialize(programs.activate_program(session, program_id))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/{program_id}/deactivate", summary="Desactivar")
def deactivate(program_id: str, session: Session = Depends(get_session)) -> dict:
    try:
        return _serialize(programs.deactivate_program(session, program_id))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/{program_id}/inspect", summary="Inspeccionar una imagen con este programa")
async def inspect(
    program_id: str,
    image: UploadFile = File(..., description="Imagen a inspeccionar."),
    session: Session = Depends(get_session),
) -> dict:
    try:
        program = programs.get_program(session, program_id)
        result = programs.inspect_image(session, program, await _uploaded(image))
        return {**result.to_dict(), "program_id": program.id, "roi": list(program.roi) if program.roi else None}
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/{program_id}", status_code=204, summary="Borrar un programa y sus fotos")
def delete(program_id: str, session: Session = Depends(get_session)) -> Response:
    try:
        programs.delete_program(session, program_id)
        return Response(status_code=204)
    except Exception as exc:
        raise _http_error(exc) from exc
