from __future__ import annotations

import time

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, WebSocket

from app.api.http_errors import to_http_error as _http_error
from app.schemas.inference import (
    AnomalyResponse,
    ClassificationResponse,
    LocalizationResponse,
    ModelInfo,
    OCRResponse,
)
from app.services.camera_session_manager import camera_session_manager
from app.services.image_service import ImageInputError, decode_image
from app.services.inference_service import InferenceError, inference_service
from app.services.inference_status import classify_inference_error
from app.services.model_registry import ModelRegistryError
from app.services.stream_runner import serve_camera_stream

from app.services.roi_contract import ROIValidationError
from app.services.roi_resolver import resolve_roi_absolute, roi_points_from_xywh
from app.services.stream_control import RoiOutOfFrame, StreamControl
from app.services.stream_runner import INFERENCE_TIMEOUT_S, serve_camera_stream

router = APIRouter(tags=["inference"])


def _http_error(exc: Exception, model_id: str | None = None) -> HTTPException:
    """Traduce cualquier error de inferencia a la forma estable del contrato.

    Una ROI inválida es un error de cliente (400) con estructura estable; el
    resto pasa por el clasificador del contrato de inferencia, que limpia el
    mensaje de información sensible (rutas de pesos, credenciales).
    """
    if isinstance(exc, ROIValidationError):
        return HTTPException(
            status_code=400,
            detail={"error": exc.code, "message": str(exc), "field": "roi"},
        )
    body = classify_inference_error(exc, model_id)
    return HTTPException(status_code=body.http_status, detail=body.to_dict())


@router.get("/models", response_model=list[ModelInfo])
def list_models() -> list[dict]:
    # Además de cada modelo, informa si el motor está listo, apagado o en error.
    return with_engine_status(inference_service.list_models(), inference_lifecycle.get_status())


@router.post("/inference/localization", response_model=LocalizationResponse)
async def localization(
    image: UploadFile = File(...),
    model_id: str | None = Query(default=None),
    conf: float = Query(default=0.25, ge=0.0, le=1.0),
    iou: float = Query(default=0.45, ge=0.0, le=1.0),
    x1: float | None = Query(default=None, description="Coordenada absoluta izquierda de la ROI."),
    y1: float | None = Query(default=None, description="Coordenada absoluta superior de la ROI."),
    x2: float | None = Query(default=None, description="Coordenada absoluta derecha de la ROI."),
    y2: float | None = Query(default=None, description="Coordenada absoluta inferior de la ROI."),
    clamp: bool = Query(default=False, description="Si la ROI excede el frame, limitarla al borde en vez de rechazarla."),
) -> dict:
    t0 = time.perf_counter()
    try:
        frame = decode_image(await image.read())
        cropped, roi_value, offset = resolve_roi_absolute(frame, x1, y1, x2, y2, clamp=clamp)
        selected, detections = inference_service.localize(cropped, model_id, conf, iou, offset)
        height, width = frame.shape[:2]
        return {
            "model_id": selected,
            "image_width": width,
            "image_height": height,
            "roi": roi_value,
            "roi_points": roi_points_from_xywh(roi_value),
            "detections": detections,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except Exception as exc:
        raise _http_error(exc, model_id) from exc


@router.post("/inference/classification", response_model=ClassificationResponse)
async def classification(
    image: UploadFile = File(...),
    model_id: str | None = Query(default=None),
    top_k: int = Query(default=5, ge=1, le=20),
    x1: float | None = Query(default=None, description="Coordenada absoluta izquierda de la ROI."),
    y1: float | None = Query(default=None, description="Coordenada absoluta superior de la ROI."),
    x2: float | None = Query(default=None, description="Coordenada absoluta derecha de la ROI."),
    y2: float | None = Query(default=None, description="Coordenada absoluta inferior de la ROI."),
    clamp: bool = Query(default=False, description="Si la ROI excede el frame, limitarla al borde en vez de rechazarla."),
) -> dict:
    t0 = time.perf_counter()
    try:
        frame = decode_image(await image.read())
        cropped, roi_value, _ = resolve_roi_absolute(frame, x1, y1, x2, y2, clamp=clamp)
        selected, predictions = inference_service.classify(cropped, model_id, top_k)
        return {
            "model_id": selected,
            "roi": roi_value,
            "roi_points": roi_points_from_xywh(roi_value),
            "predictions": predictions,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except Exception as exc:
        raise _http_error(exc, model_id) from exc


@router.post("/inference/ocr", response_model=OCRResponse)
async def ocr(
    image: UploadFile = File(...),
    model_id: str | None = Query(default=None),
    x1: float | None = Query(default=None, description="Coordenada absoluta izquierda de la ROI."),
    y1: float | None = Query(default=None, description="Coordenada absoluta superior de la ROI."),
    x2: float | None = Query(default=None, description="Coordenada absoluta derecha de la ROI."),
    y2: float | None = Query(default=None, description="Coordenada absoluta inferior de la ROI."),
    clamp: bool = Query(default=False, description="Si la ROI excede el frame, limitarla al borde en vez de rechazarla."),
) -> dict:
    t0 = time.perf_counter()
    try:
        frame = decode_image(await image.read())
        cropped, roi_value, offset = resolve_roi_absolute(frame, x1, y1, x2, y2, clamp=clamp)
        selected, results = inference_service.ocr(cropped, model_id, offset)
        return {
            "model_id": selected,
            "roi": roi_value,
            "roi_points": roi_points_from_xywh(roi_value),
            "results": results,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except Exception as exc:
        raise _http_error(exc, model_id) from exc


@router.post("/inference/anomaly", response_model=AnomalyResponse)
async def anomaly(
    image: UploadFile = File(...),
    reference_image: UploadFile = File(...),
    model_id: str | None = Query(default=None),
    difference_threshold: int | None = Query(default=None, ge=0, le=255),
    x1: float | None = Query(default=None, description="Coordenada absoluta izquierda de la ROI."),
    y1: float | None = Query(default=None, description="Coordenada absoluta superior de la ROI."),
    x2: float | None = Query(default=None, description="Coordenada absoluta derecha de la ROI."),
    y2: float | None = Query(default=None, description="Coordenada absoluta inferior de la ROI."),
    clamp: bool = Query(default=False, description="Si la ROI excede el frame, limitarla al borde en vez de rechazarla."),
) -> dict:
    t0 = time.perf_counter()
    try:
        frame = decode_image(await image.read())
        reference = decode_image(await reference_image.read())
        cropped, roi_value, offset = resolve_roi_absolute(frame, x1, y1, x2, y2, clamp=clamp)
        reference_cropped, _, _ = resolve_roi_absolute(reference, x1, y1, x2, y2, clamp=clamp)
        selected, score, regions = inference_service.anomaly_reference(
            cropped,
            reference_cropped,
            model_id,
            difference_threshold,
            offset,
        )
        return {
            "model_id": selected,
            "roi": roi_value,
            "roi_points": roi_points_from_xywh(roi_value),
            "anomaly_score": score,
            "regions": regions,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except Exception as exc:
        raise _http_error(exc, model_id) from exc


@router.websocket("/ws/inference-stream")
async def inference_stream(
    websocket: WebSocket,
    camera_id: str = Query(default="0"),
    model_id: str | None = Query(default=None),
    conf: float = Query(default=0.25, ge=0.0, le=1.0),
    iou: float = Query(default=0.45, ge=0.0, le=1.0),
    infer_every_n_frames: int = Query(default=3, ge=1, le=120),
    inference_timeout_s: float = Query(default=INFERENCE_TIMEOUT_S, gt=0, le=5.0),
    roi: str | None = Query(default=None),
    x1: int | None = Query(default=None),
    y1: int | None = Query(default=None),
    x2: int | None = Query(default=None),
    y2: int | None = Query(default=None),
) -> None:
    def infer(frame) -> list[dict]:
        # La captura entrega el frame completo; el ROI se valida y aplica aquí.
        # Un ROI inválido lanza ROIValidationError, que el stream_runner traduce
        # en un aviso al cliente sin cerrar la conexión.
        cropped, _, offset = resolve_roi_absolute(frame, x1, y1, x2, y2, clamp=clamp)
        _, detections = inference_service.localize(cropped, model_id, conf, iou, offset)
        # Coordenadas absolutas del frame original, recortadas a sus límites.
        return normalize_detections(detections, width, height)

    await serve_camera_stream(
        websocket,
        camera_session_manager,
        camera_id,
        "Cámara detectada. Iniciando inferencia.",
        infer=infer,
        infer_every_n_frames=infer_every_n_frames,
        inference_timeout_s=inference_timeout_s,
        control=control,
    )
