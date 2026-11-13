"""
Endpoint de estado del servicio de inferencia (J-BACKEND).

`GET /inference/status` reporta si el modelo está disponible, con una estructura
estable, leyendo el ciclo de vida (E02) y el registro de modelos. No ejecuta
inferencia ni toca los endpoints existentes.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.services.inference_service import inference_service
from app.services.inference_status import InferenceStatusService

router = APIRouter(tags=["inference"])


def _lifecycle_state_from(request: Request):
    """
    Estado del ciclo de vida del motor, desde app.state (donde lo deja el
    lifespan de E02). Si no está disponible, se reporta como no inicializado,
    sin fallar: el endpoint de estado nunca debe caerse.
    """
    lifecycle = getattr(request.app.state, "inference_lifecycle", None)
    if lifecycle is None:
        return ("not_initialized", None)
    status = lifecycle.get_status()
    return (status.state.value, status.last_error)


@router.get(
    "/inference/status",
    summary="Estado de disponibilidad del servicio de inferencia",
    description=(
        "Reporta si el motor de inferencia está cargado y listo, el estado del "
        "ciclo de vida, el modelo por defecto de cada tarea y la disponibilidad "
        "de cada modelo registrado. No ejecuta inferencia ni expone la "
        "configuración interna de los modelos."
    ),
)
def inference_status(request: Request) -> dict:
    service = InferenceStatusService(
        inference_service,
        lambda: _lifecycle_state_from(request),
    )
    return service.get_status().to_dict()
