"""
Estado observable y mapeo de errores del servicio de inferencia (J-BACKEND).

Reúne, para un endpoint de estado, la información del ciclo de vida (E02) y del
registro de modelos, y traduce los errores del servicio de inferencia a la
forma estable del contrato (`InferenceErrorBody`).

No modifica el servicio de inferencia ni el ciclo de vida: los consulta.
"""

from __future__ import annotations

from typing import Optional

from app.services.inference_contract import (
    ERROR_INFERENCE_FAILED,
    ERROR_INTERNAL,
    ERROR_INVALID_INPUT,
    ERROR_MODEL_NOT_FOUND,
    ERROR_MODEL_UNAVAILABLE,
    InferenceErrorBody,
    InferenceStatus,
    build_status,
    scrub_message,
)
from app.services.inference_service import InferenceError, InferenceService
from app.services.model_registry import ModelRegistryError

# Tareas que el servicio reconoce; se usa para reportar el modelo por defecto de cada una.
_TASKS = ("localization", "classification", "ocr", "anomaly")


class InferenceStatusService:
    """
    Arma el estado observable del servicio de inferencia.

    Recibe el servicio de inferencia (para la lista de modelos y sus
    disponibilidades) y una función que entrega el estado del ciclo de vida,
    para no acoplarse a cómo se obtiene ese estado (singleton, app.state, etc.).
    """

    def __init__(
        self,
        service: InferenceService,
        lifecycle_state_provider,
    ) -> None:
        self._service = service
        self._lifecycle_state = lifecycle_state_provider

    def get_status(self) -> InferenceStatus:
        state, last_error = self._lifecycle_state()
        models = self._service.list_models()

        default_models: dict[str, Optional[str]] = {}
        for task in _TASKS:
            try:
                default_models[task] = self._service.registry.default_for(task)["id"]
            except ModelRegistryError:
                default_models[task] = None

        # La configuración de cada modelo (p. ej. rutas de pesos) no se expone
        public_models = [
            {k: v for k, v in m.items() if k != "config"} for m in models
        ]
        return build_status(state, last_error, public_models, default_models)


def classify_inference_error(exc: Exception, model_id: Optional[str] = None) -> InferenceErrorBody:
    """
    Traduce una excepción del servicio de inferencia a la forma estable del
    contrato, con el mensaje ya limpio de información sensible.

    - Modelo inexistente o deshabilitado → MODEL_NOT_FOUND (404)
    - Backend del modelo no instalado → MODEL_UNAVAILABLE (503)
    - Imagen o parámetros inválidos → INVALID_INPUT (400)
    - El modelo falló al predecir → INFERENCE_FAILED (502)
    - Cualquier otra cosa → INTERNAL_ERROR (500)
    """
    mensaje = scrub_message(str(exc))

    if isinstance(exc, ModelRegistryError):
        return InferenceErrorBody(ERROR_MODEL_NOT_FOUND, mensaje, model_id)

    if isinstance(exc, InferenceError):
        texto = str(exc).lower()
        if "backend" in texto or "no configurado" in texto or "requiere" in texto:
            return InferenceErrorBody(ERROR_MODEL_UNAVAILABLE, mensaje, model_id)
        if "no se pudo cargar" in texto:
            return InferenceErrorBody(ERROR_MODEL_UNAVAILABLE, mensaje, model_id)
        if "falló la inferencia" in texto:
            return InferenceErrorBody(ERROR_INFERENCE_FAILED, mensaje, model_id)
        return InferenceErrorBody(ERROR_INFERENCE_FAILED, mensaje, model_id)

    # ImageInputError y otros de validación de entrada
    if exc.__class__.__name__ == "ImageInputError":
        return InferenceErrorBody(ERROR_INVALID_INPUT, mensaje, model_id)

    return InferenceErrorBody(ERROR_INTERNAL, mensaje, model_id)
