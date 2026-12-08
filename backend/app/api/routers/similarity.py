"""
Similitud contra un producto modelo (golden sample).

Vive bajo /inference para quedar cubierto por el límite de tamaño de subida
(MaxBodySizeMiddleware): el cuerpo completo, con todas las imágenes, no puede
pasar de MAX_UPLOAD_BYTES.
"""

from __future__ import annotations

from fastapi import APIRouter, File, Query, UploadFile

from app.api.http_errors import to_http_error
from app.services.image_service import ImageInputError, decode_image
from app.services.roi_resolver import resolve_roi_absolute
from app.services.similarity_service import (
    DEFAULT_THRESHOLD_PERCENT,
    MAX_GOOD_SAMPLES,
    similarity_service,
)

router = APIRouter(tags=["similarity"])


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
