"""
Similitud contra un producto modelo (golden sample).

Vive bajo /inference para quedar cubierto por el límite de tamaño de subida
(MaxBodySizeMiddleware): el cuerpo completo, con todas las imágenes, no puede
pasar de MAX_UPLOAD_BYTES.
"""

from __future__ import annotations

import contextlib
import logging
import time
from typing import Optional

from fastapi import APIRouter, File, Query, UploadFile, WebSocket, WebSocketDisconnect

from app.api.http_errors import to_http_error
from app.db.session import session_scope
from app.services import inspection_program_service as programs
from app.services import similarity_service as similarity_module
from app.services.camera_session_manager import camera_session_manager
from app.services.image_service import ImageInputError, decode_image, resolve_roi_request
from app.services.inspection_program_service import NoActiveProgramError, ProgramNotFoundError
from app.services.product_pass import DEFAULT_PRESENCE_PERCENT, ProductPassTracker
from app.services.redaction import redact_source
from app.services.roi_resolver import resolve_roi_absolute
from app.services.similarity_service import (
    DEFAULT_THRESHOLD_PERCENT,
    MAX_GOOD_SAMPLES,
    similarity_service,
)
from app.services.stream_control import RoiOutOfFrame, StreamControl
from app.services.stream_runner import InferOutput, serve_camera_stream

logger = logging.getLogger(__name__)

router = APIRouter(tags=["similarity"])

# Calcular un vector tarda ~25–60 ms en CPU: el plazo del stream de YOLO (0.1 s)
# dejaría sin resultado los frames de un equipo cargado.
SIMILARITY_TIMEOUT_S = 0.5


async def _read(upload: UploadFile) -> bytes:
    return await upload.read()


@router.post(
    "/inference/similarity",
    summary="Similitud contra un producto modelo",
    description=(
        "Compara `image` contra `reference_image` (el producto modelo) y devuelve "
        "qué tan parecida es, en porcentaje, y si pasa el umbral. Con `good_samples` "
        "(fotos de producto bueno de la misma línea) el porcentaje se calibra. "
        "Si se envía una ROI (x1, y1, x2, y2), se recorta igual en todas las "
        "imágenes, que deben venir de la misma cámara."
    ),
)
async def similarity(
    image: UploadFile = File(..., description="Imagen a inspeccionar."),
    reference_image: UploadFile = File(..., description="Producto modelo."),
    good_samples: list[UploadFile] = File(
        default=[], description=f"Fotos de producto bueno para calibrar (máx. {MAX_GOOD_SAMPLES})."
    ),
    threshold: float = Query(
        default=DEFAULT_THRESHOLD_PERCENT, ge=0.0, le=100.0, description="Umbral de aprobación, en %."
    ),
    x1: float | None = Query(default=None, description="Coordenada absoluta izquierda de la ROI."),
    y1: float | None = Query(default=None, description="Coordenada absoluta superior de la ROI."),
    x2: float | None = Query(default=None, description="Coordenada absoluta derecha de la ROI."),
    y2: float | None = Query(default=None, description="Coordenada absoluta inferior de la ROI."),
    clamp: bool = Query(default=False, description="Si la ROI excede la imagen, limitarla al borde."),
) -> dict:
    try:
        if len(good_samples) > MAX_GOOD_SAMPLES:
            raise ImageInputError(
                f"Se permiten como máximo {MAX_GOOD_SAMPLES} fotos de producto bueno."
            )

        def crop(data: bytes):
            cropped, roi_value, _ = resolve_roi_absolute(
                decode_image(data), x1, y1, x2, y2, clamp=clamp
            )
            return cropped, roi_value

        target, roi_value = crop(await _read(image))
        reference, _ = crop(await _read(reference_image))
        goods = [crop(await _read(sample))[0] for sample in good_samples]

        result = similarity_service.compare(target, reference, goods, threshold)
        return {**result.to_dict(), "roi": roi_value}
    except Exception as exc:
        raise to_http_error(exc) from exc


# ── Inspección en vivo ────────────────────────────────────────────────────────

async def _reject(websocket: WebSocket, camera_id: str, error: str, description: str, code: int) -> None:
    """Rechaza la conexión antes de abrir la cámara (sin programa, programa inexistente…)."""
    await websocket.accept()
    with contextlib.suppress(RuntimeError, WebSocketDisconnect, OSError):
        await websocket.send_json(
            {
                "connected": False,
                "camera_id": redact_source(camera_id),
                "stream_state": "error",
                "recoverable": False,
                "error": error,
                "description": description,
            }
        )
        await websocket.close(code=code)


@router.websocket("/ws/similarity-stream")
async def similarity_stream(
    websocket: WebSocket,
    camera_id: str = Query(default="0"),
    program_id: Optional[str] = Query(default=None, description="Programa a usar; sin él, el activo."),
    infer_every_n_frames: int = Query(default=3, ge=1, le=120),
    inference_timeout_s: float = Query(default=SIMILARITY_TIMEOUT_S, gt=0, le=5.0),
    presence_percent: float = Query(default=DEFAULT_PRESENCE_PERCENT, ge=0.0, le=100.0),
    roi: Optional[str] = Query(default=None),
    x1: Optional[int] = Query(default=None),
    y1: Optional[int] = Query(default=None),
    x2: Optional[int] = Query(default=None),
    y2: Optional[int] = Query(default=None),
) -> None:
    """
    Video en vivo comparando, en cada frame inferido, la zona de la ROI contra
    el producto modelo del programa.

    Mismo protocolo que /ws/inference-stream (incluye `update_roi`); cada
    frame inferido agrega `similarity` con el % actual, si pasa el umbral y el
    resultado del último producto que terminó de pasar.
    """
    try:
        with session_scope() as session:
            program = (
                programs.get_program(session, program_id)
                if program_id
                else programs.get_active_program(session)
            )
            profile = programs.ensure_profile(program)
            info = {
                "id": program.id,
                "name": program.name,
                "threshold": float(program.threshold_percent),
                "roi": program.roi,
            }
    except (ProgramNotFoundError, NoActiveProgramError) as exc:
        await _reject(websocket, camera_id, exc.code, str(exc), 1008)
        return
    except Exception:
        logger.exception("No se pudo preparar el programa de inspección")
        await _reject(
            websocket, camera_id, "PROGRAM_UNAVAILABLE",
            "No se pudo preparar el programa de inspección.", 1011,
        )
        return

    # ROI: la de la URL o update_roi; si no hay, la del programa
    control = StreamControl()
    if any(v is not None for v in (x1, y1, x2, y2)) or roi:
        control.set_initial_roi(roi, x1, y1, x2, y2)
    tracker = ProductPassTracker(threshold_percent=info["threshold"], presence_percent=presence_percent)
    service = similarity_module.similarity_service

    def infer(frame, active_roi) -> InferOutput:
        zone = active_roi or info["roi"]
        cropped = frame
        if zone is not None:
            try:
                cropped, _, _ = resolve_roi_request(frame, None, *zone)
            except ImageInputError as exc:
                raise RoiOutOfFrame(str(exc)) from exc
        result = service.compare_with_profile(cropped, profile, info["threshold"])
        tracker.update(result.similarity_percent, time.time())
        return InferOutput(
            detections=[],
            extra={
                "similarity": {
                    "program_id": info["id"],
                    "program_name": info["name"],
                    "similarity_percent": round(result.similarity_percent, 1),
                    "passed": result.passed,
                    "threshold_percent": info["threshold"],
                    "calibrated": result.calibration.calibrated,
                    "roi": list(zone) if zone is not None else None,
                    **tracker.snapshot(),
                }
            },
        )

    await serve_camera_stream(
        websocket,
        camera_session_manager,
        camera_id,
        f"Cámara detectada. Inspeccionando con el programa '{info['name']}'.",
        infer=infer,
        infer_every_n_frames=infer_every_n_frames,
        inference_timeout_s=inference_timeout_s,
        control=control,
    )

