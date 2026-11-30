"""
Estados de ciclo de vida de la conexión del stream (OMC-21).

El stream de cámara ya le avisa al cliente cuándo queda conectado y por qué se
cierra, pero lo hace con banderas sueltas: `connected` en true o false, un
`error` con su código y un código de cierre del WebSocket. El frontend tenía que
interpretar esa combinación para saber "en qué va" la conexión.

Este módulo le pone un nombre explícito a ese ciclo de vida. Es una sola
etiqueta, `stream_state`, que acompaña a cada aviso del socket para que el
cliente la muestre tal cual, sin deducir nada:

  - connecting:   el cliente abrió el socket y todavía no llega la confirmación
                  de que la cámara quedó lista. Es el estado implícito del lado
                  del cliente mientras espera el primer mensaje del servidor.
  - active:       la cámara quedó lista y el video ya fluye.
  - stopped:      un cierre controlado: un operador detuvo la sesión, el servicio
                  se está apagando o el stream se cerró de forma normal.
  - disconnected: a este cliente lo expulsó un operador.
  - error:        un fallo (cámara no disponible, lectura, procesamiento o un
                  rechazo por política) cerró el stream.

Importante: este módulo NO cambia ningún código de cierre del WebSocket ni ningún
campo que el stream ya enviaba. Solo agrega `stream_state`, de modo que la causa
del cierre tenga, además de su código, una palabra estable que el cliente pueda
mostrar directamente.
"""

from __future__ import annotations

# Las cinco etapas por las que pasa una conexión, como cadenas estables: el
# frontend las consume tal cual, así que su valor es parte del contrato.
STATE_CONNECTING = "connecting"
STATE_ACTIVE = "active"
STATE_STOPPED = "stopped"
STATE_DISCONNECTED = "disconnected"
STATE_ERROR = "error"

# Cada causa de cierre (la misma cadena que ya viaja en el campo `error`, p. ej.
# "SESSION_STOPPED") se traduce a un estado de ciclo de vida. Solo distinguimos
# dos familias "no-error": los cierres controlados (stopped) y la expulsión del
# propio cliente (disconnected). Todo lo demás —fallos de cámara, de lectura, de
# procesamiento y los rechazos por política— es un cierre anómalo para el
# cliente, así que cae en `error`.
_CAUSE_TO_STATE: dict[str, str] = {
    # Cierres controlados: la sesión terminó a propósito, no por un fallo.
    "SESSION_STOPPED": STATE_STOPPED,        # un operador detuvo la sesión
    "STREAM_CLOSED": STATE_STOPPED,          # el slot se cerró de forma normal
    "SERVICE_SHUTTING_DOWN": STATE_STOPPED,  # el servidor se está apagando
    "SERVICE_SHUTDOWN": STATE_STOPPED,
    # A este cliente en particular lo sacó un operador.
    "CLIENT_DISCONNECTED": STATE_DISCONNECTED,
}


def state_for_cause(cause: str | None) -> str:
    """
    Traduce la causa de un cierre a su estado de ciclo de vida.

    Lo que no sea un cierre controlado ni una expulsión se considera un cierre
    anómalo desde la perspectiva del cliente, así que cae en `error`. Esto
    incluye a propósito los rechazos por política (cámara ocupada o cámara
    distinta): para el cliente, "no pude entrar al stream" se muestra como error,
    aunque del lado del servidor haya sido una decisión deliberada.
    """
    if cause is None:
        return STATE_ERROR
    return _CAUSE_TO_STATE.get(cause, STATE_ERROR)
