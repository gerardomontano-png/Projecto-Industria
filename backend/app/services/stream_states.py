"""
Estados de ciclo de vida de la conexión del stream (OMC-21).

El stream de cámara avisa al cliente, por el MISMO WebSocket, en qué va la
conexión. Dos piezas viajan con cada aviso:

  - `stream_state`: la etapa del ciclo de vida, como etiqueta estable:
      - connecting:   PRIMER estado. Se emite al aceptar el socket, antes de
                      adquirir la cámara.
      - active:       la cámara quedó lista y el video fluye.
      - stopped:      cierre controlado (un operador detuvo la sesión, el
                      servicio se apaga o el stream se cerró normalmente).
      - disconnected: a este cliente lo expulsó un operador.
      - error:        falló la apertura o el procesamiento.
    La secuencia normal es: connecting → active. Si la apertura falla:
    connecting → error.

  - `recoverable`: en los avisos de error/cierre, si tiene sentido que el cliente
    reintente. Separa lo transitorio ("intente más tarde") de lo deliberado,
    terminal o de un error interno.

Este módulo NO cambia ningún código de cierre del WebSocket; solo define las
etiquetas y las reglas de `stream_state` y `recoverable`.
"""

from __future__ import annotations

# Las cinco etapas del ciclo de vida, como cadenas estables (parte del contrato
# que consume el frontend).
STATE_CONNECTING = "connecting"
STATE_ACTIVE = "active"
STATE_STOPPED = "stopped"
STATE_DISCONNECTED = "disconnected"
STATE_ERROR = "error"

# Traducción de la causa de un cierre (la misma cadena que viaja en `error`) a su
# estado. Los cierres controlados son "stopped"; la expulsión del cliente,
# "disconnected"; todo lo demás —fallos y rechazos por política— es "error".
_CAUSE_TO_STATE: dict[str, str] = {
    "SESSION_STOPPED": STATE_STOPPED,        # un operador detuvo la sesión
    "STREAM_CLOSED": STATE_STOPPED,          # el slot se cerró de forma normal
    "SERVICE_SHUTTING_DOWN": STATE_STOPPED,  # el servidor se está apagando
    "SERVICE_SHUTDOWN": STATE_STOPPED,
    "CLIENT_DISCONNECTED": STATE_DISCONNECTED,
}

# Causas ante las que reintentar PUEDE funcionar: condiciones de disponibilidad o
# de política, transitorias, donde nada quedó roto del lado del servidor.
#   - CAMERA_BUSY / CAMERA_MISMATCH: otro cliente u otra cámara; al liberarse,
#     un reintento entra.
#   - CAMERA_UNAVAILABLE / CAMERA_NO_FRAMES: la cámara no responde todavía, pero
#     puede volver.
# Todo lo demás es NO recuperable: lo deliberado (un operador actuó), lo terminal
# (el servicio se apaga, cierre normal) y los errores internos
# (CAMERA_READ_ERROR, CAMERA_STALLED, STREAM_ERROR) y, por regla explícita del
# contrato, también las causas DESCONOCIDAS.
_RECOVERABLE: set[str] = {
    "CAMERA_BUSY",
    "CAMERA_MISMATCH",
    "CAMERA_UNAVAILABLE",
    "CAMERA_NO_FRAMES",
}


def state_for_cause(cause: str | None) -> str:
    """Traduce la causa de un cierre a su estado de ciclo de vida (error si no se reconoce)."""
    if cause is None:
        return STATE_ERROR
    return _CAUSE_TO_STATE.get(cause, STATE_ERROR)


def is_recoverable(cause: str | None) -> bool:
    """
    ¿Tiene sentido que el cliente reintente ante esta causa de cierre?

    Solo es recuperable un conjunto explícito de condiciones transitorias de
    disponibilidad o de política (ver `_RECOVERABLE`). Todo lo demás —cierres
    deliberados o terminales, errores internos como STREAM_ERROR, y cualquier
    causa DESCONOCIDA— se considera NO recuperable: ante la duda, no invitamos a
    reintentar algo que podría estar realmente roto.
    """
    return cause in _RECOVERABLE
