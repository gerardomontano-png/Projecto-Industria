"""
Contrato de estados y errores del WebSocket de inferencia (OMC-21).

Define los estados por los que pasa una sesión de inferencia vista desde el
cliente y la forma estructurada de cada mensaje, para que cualquier cliente
pueda consumirlos sin interpretar texto libre.

Estados (del ciclo de una conexión):

    connecting ──▶ active ──▶ stopped        (cierre ordenado por el servidor)
         │           │
         │           └──────▶ disconnected   (el cliente se fue)
         └──────────────────▶ error          (fallo recuperable o no)

  - `connecting`: estado inicial, emitido al abrir la conexión, mientras se
    reserva la cámara y se prepara el stream.
  - `active`: la sesión está transmitiendo; es el estado de operación normal.
  - `stopped`: el servidor terminó la sesión de forma ordenada (un operador la
    detuvo, el servicio se apaga, la cámara dejó de dar frames). La sesión queda
    liberada y el servicio disponible para otra conexión.
  - `disconnected`: el cliente cerró la conexión por su lado.
  - `error`: ocurrió un fallo; el mensaje indica si es recuperable.

Este contrato es **compatible con el ciclo de vida de M07** (OMC-62): no cambia
los estados del gestor de cámara ni los códigos de cierre; traduce las causas
que M07 ya produce (SESSION_STOPPED, CLIENT_DISCONNECTED, CAMERA_BUSY, ...) a
estos cinco estados observables.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional


class StreamState(str, Enum):
    CONNECTING = "connecting"
    ACTIVE = "active"
    STOPPED = "stopped"
    DISCONNECTED = "disconnected"
    ERROR = "error"


# Tipo de mensaje: un cliente distingue un cambio de estado de un error por este
# campo, sin tener que mirar el estado.
MSG_STATE = "state"
MSG_ERROR = "error"


# ── Clasificación de causas ───────────────────────────────────────────────────

# Causas (los códigos que M07 y el stream ya producen) que terminan la sesión de
# forma ORDENADA → estado `stopped`. La sesión se libera y el servicio queda listo.
_STOPPED_CAUSES = {
    "SESSION_STOPPED",          # un operador detuvo la sesión
    "CLIENT_DISCONNECTED",      # un operador desconectó al cliente
    "SERVICE_SHUTTING_DOWN",    # el servidor se está apagando
    "SERVICE_SHUTDOWN",
    "CAMERA_NO_FRAMES",         # la cámara dejó de dar frames (fin normal)
    "STREAM_CLOSED",
}

# Causas de ERROR y si son recuperables (el cliente puede reintentar) o no.
# recuperable = el problema puede desaparecer en un reintento posterior.
_ERROR_CAUSES: dict[str, bool] = {
    "CAMERA_BUSY": True,            # otra conexión usa la cámara; reintentar luego
    "CAMERA_MISMATCH": True,        # la sesión usa otra cámara; reintentar con la correcta
    "CAMERA_UNAVAILABLE": True,     # la cámara no abrió; puede volver
    "CAMERA_READ_ERROR": True,      # error de lectura; puede recuperarse
    "CAMERA_STALLED": True,         # la cámara se estancó; puede reconectarse
    "STREAM_ERROR": False,          # error interno de procesamiento; no se asume recuperable
}


# ── Mensajes estructurados ────────────────────────────────────────────────────

@dataclass(frozen=True)
class StateMessage:
    """Un mensaje de cambio de estado, estable y consumible por cualquier cliente."""

    state: StreamState
    description: str
    details: dict[str, Any]

    def to_dict(self) -> dict:
        return {
            "type": MSG_STATE,
            "state": self.state.value,
            "description": self.description,
            **self.details,
        }


@dataclass(frozen=True)
class ErrorMessage:
    """Un error con código estable, descripción y si es recuperable."""

    code: str
    description: str
    recoverable: bool
    details: dict[str, Any]

    def to_dict(self) -> dict:
        return {
            "type": MSG_ERROR,
            "state": StreamState.ERROR.value,
            "code": self.code,
            "description": self.description,
            "recoverable": self.recoverable,
            **self.details,
        }


def connecting_message(camera_id: str, **details: Any) -> StateMessage:
    return StateMessage(
        StreamState.CONNECTING,
        "Preparando la sesión de inferencia.",
        {"camera_id": camera_id, **details},
    )


def active_message(camera_id: str, **details: Any) -> StateMessage:
    return StateMessage(
        StreamState.ACTIVE,
        "Sesión de inferencia activa; transmitiendo.",
        {"camera_id": camera_id, **details},
    )


def stopped_message(camera_id: str, cause: str, description: str, **details: Any) -> StateMessage:
    return StateMessage(
        StreamState.STOPPED,
        description,
        {"camera_id": camera_id, "cause": cause, **details},
    )


def disconnected_message(camera_id: str, **details: Any) -> StateMessage:
    return StateMessage(
        StreamState.DISCONNECTED,
        "El cliente cerró la conexión.",
        {"camera_id": camera_id, **details},
    )


def error_message(code: str, description: str, camera_id: Optional[str] = None,
                  recoverable: Optional[bool] = None, **details: Any) -> ErrorMessage:
    """
    Construye un mensaje de error. Si no se indica `recoverable`, se deduce del
    código con `is_recoverable`.
    """
    rec = is_recoverable(code) if recoverable is None else recoverable
    extra = dict(details)
    if camera_id is not None:
        extra["camera_id"] = camera_id
    return ErrorMessage(code, description, rec, extra)


# ── Reglas de clasificación ───────────────────────────────────────────────────

def is_stopped_cause(cause: str) -> bool:
    """¿Esta causa corresponde a un cierre ordenado (estado `stopped`)?"""
    return cause in _STOPPED_CAUSES


def is_recoverable(code: str) -> bool:
    """¿Un error con este código puede desaparecer en un reintento?"""
    return _ERROR_CAUSES.get(code, False)


def classify_cause(cause: str) -> StreamState:
    """
    A qué estado observable corresponde una causa del stream/M07.

    Una causa de cierre ordenado → `stopped`; cualquier otra conocida como error
    → `error`. Es la traducción entre las causas internas y los cinco estados.
    """
    if is_stopped_cause(cause):
        return StreamState.STOPPED
    return StreamState.ERROR
