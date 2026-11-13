"""
Contrato de operación observable del servicio de inferencia (J-BACKEND).

Este módulo fija, en un solo lugar, la forma estable de lo que el backend
expone hacia afuera: el estado del servicio y los errores controlados. Los
endpoints de inferencia (localización, clasificación, OCR, anomalía) ya
devuelven sus estructuras tipadas en `app/schemas/inference.py`; aquí se
añaden las dos piezas que faltaban para cerrar el contrato observable:

  - `InferenceStatus`: el estado de disponibilidad del modelo, derivado del
    ciclo de vida (E02) y del registro de modelos, para un endpoint de estado.
  - `InferenceErrorBody`: la forma estable de un error (código legible +
    mensaje), para que un modelo ausente o inválido produzca una respuesta
    comprensible en vez de un 500 genérico.
  - `scrub_message`: limpia un mensaje de error de rutas de pesos y detalles
    internos antes de exponerlo, para no filtrar información sensible (criterio
    de "registrar el tiempo de inferencia sin exponer información sensible").

No depende de ningún backend de ML: trabaja con los datos que el servicio de
inferencia y el ciclo de vida ya producen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

# Códigos de error estables del contrato. Son parte de la interfaz: un cliente
# puede ramificar sobre ellos sin interpretar el texto del mensaje.
ERROR_MODEL_NOT_FOUND = "MODEL_NOT_FOUND"        # el modelo pedido no existe o está deshabilitado
ERROR_MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"    # el backend del modelo no está instalado/listo
ERROR_INVALID_INPUT = "INVALID_INPUT"            # imagen o parámetros inválidos
ERROR_INFERENCE_FAILED = "INFERENCE_FAILED"      # el modelo falló durante la predicción
ERROR_INTERNAL = "INTERNAL_ERROR"                # cualquier otra causa no prevista

# Código HTTP sugerido para cada error del contrato
ERROR_HTTP_STATUS: dict[str, int] = {
    ERROR_MODEL_NOT_FOUND: 404,
    ERROR_MODEL_UNAVAILABLE: 503,
    ERROR_INVALID_INPUT: 400,
    ERROR_INFERENCE_FAILED: 502,
    ERROR_INTERNAL: 500,
}


# ── Limpieza de mensajes ──────────────────────────────────────────────────────

# Rutas de archivo (pesos del modelo, rutas internas) y secretos que no deben
# salir en un mensaje de error observable.
_WINDOWS_PATH = re.compile(r"[A-Za-z]:\\[^\s'\"]+")
_UNIX_PATH = re.compile(r"(?:/[^/\s'\"]+){2,}")
_WEIGHTS_FILE = re.compile(r"\b[\w\-.]+\.(?:pt|pth|onnx|engine|weights|bin)\b", re.IGNORECASE)
_USERINFO = re.compile(r"[a-zA-Z][a-zA-Z0-9+.\-]*://[^/\s@]+@")


def scrub_message(message: str) -> str:
    """
    Quita de un mensaje de error lo que no debe exponerse: rutas de pesos,
    rutas internas del servidor y credenciales dentro de URLs.

    Conserva el texto explicativo para que el error siga siendo comprensible.
    """
    if not message:
        return "Error de inferencia."
    out = _USERINFO.sub(lambda m: m.group().split("://")[0] + "://***@", message)
    out = _WINDOWS_PATH.sub("<ruta oculta>", out)
    out = _UNIX_PATH.sub("<ruta oculta>", out)
    out = _WEIGHTS_FILE.sub("<pesos>", out)
    return out.strip()


# ── Estado del servicio ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class ModelAvailability:
    """Disponibilidad de un modelo del registro, sin exponer su configuración."""

    id: str
    task: str
    backend: str
    default: bool
    enabled: bool
    available: bool   # su backend está instalado
    loaded: bool      # ya se cargó en memoria

    def to_dict(self) -> dict:
        return {
            "id": self.id, "task": self.task, "backend": self.backend,
            "default": self.default, "enabled": self.enabled,
            "available": self.available, "loaded": self.loaded,
        }


@dataclass(frozen=True)
class InferenceStatus:
    """
    Estado observable del servicio de inferencia.

    `service_state` viene del ciclo de vida (E02): `available` cuando el motor
    está listo, `loading` durante el arranque, `error` si la carga falló,
    etc. `ready` es el booleano simple que un health-check necesita.
    """

    service_state: str
    ready: bool
    last_error: Optional[str]
    default_models: dict[str, Optional[str]]   # tarea → id del modelo por defecto
    models: list[ModelAvailability] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "service_state": self.service_state,
            "ready": self.ready,
            "last_error": self.last_error,
            "default_models": self.default_models,
            "models": [m.to_dict() for m in self.models],
        }


# ── Error observable ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class InferenceErrorBody:
    """Forma estable de un error del servicio de inferencia."""

    error: str          # uno de los códigos ERROR_*
    message: str        # texto legible, ya limpio de información sensible
    model_id: Optional[str] = None

    @property
    def http_status(self) -> int:
        return ERROR_HTTP_STATUS.get(self.error, 500)

    def to_dict(self) -> dict:
        return {"error": self.error, "message": self.message, "model_id": self.model_id}


def build_status(lifecycle_state: str, last_error: Optional[str],
                 models: list[dict[str, Any]],
                 default_models: dict[str, Optional[str]]) -> InferenceStatus:
    """Arma el estado observable a partir de los datos del ciclo de vida y el registro."""
    disponibilidad = [
        ModelAvailability(
            id=m["id"], task=m["task"], backend=m["backend"],
            default=bool(m.get("default", False)), enabled=bool(m.get("enabled", True)),
            available=bool(m.get("available", False)), loaded=bool(m.get("loaded", False)),
        )
        for m in models
    ]
    return InferenceStatus(
        service_state=lifecycle_state,
        ready=(lifecycle_state == "available"),
        last_error=scrub_message(last_error) if last_error else None,
        default_models=default_models,
        models=disponibilidad,
    )
