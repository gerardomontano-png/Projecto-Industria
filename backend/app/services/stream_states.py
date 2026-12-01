"""
Estados de ciclo de vida de la conexión del stream (OMC-21).

El stream de cámara ya le avisa al cliente cuándo queda conectado y por qué se
cierra, pero lo hace con banderas sueltas: `connected` en true o false, un
`error` con su código y un código de cierre del WebSocket. El frontend tenía que
interpretar esa combinación para saber "en qué va" la conexión.

Este módulo le pone un nombre explícito a ese ciclo de vida. Dos piezas viajan
con cada aviso del socket:

  - `stream_state`: una etiqueta de estado que el cliente muestra tal cual.
      - connecting:   el cliente abrió el socket y aún no llega la confirmación
                      de que la cámara quedó lista (estado del lado del cliente,
                      mientras espera el primer mensaje del servidor).
      - active:       la cámara quedó lista y el video ya fluye.
      - stopped:      cierre controlado (un operador detuvo la sesión, el
                      servicio se apaga o el stream se cerró normalmente).
      - disconnected: a este cliente lo expulsó un operador.
      - error:        un fallo (cámara no disponible, lectura, procesamiento o un
                      rechazo por política) cerró el stream.

  - `recoverable`: en los avisos de error/cierre, si tiene sentido que el cliente
      reintente. Separa lo transitorio ("intente de nuevo") de lo deliberado o
      terminal, para que el frontend decida si reintenta solo o muestra un fin.

Este módulo NO cambia ningún código de cierre del WebSocket ni ningún campo que
el stream ya enviaba: solo agrega `stream_state` y `recoverable`.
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

# Causas de cierre que NO se resuelven reintentando: son deliberadas (un operador
# actuó) o terminales (el servicio se apaga, el slot se cerró normalmente). Ante
# ellas el cliente no debería reintentar en automático. Todo lo que no esté aquí
# se considera recuperable: condiciones transitorias o de "intente más tarde"
# (cámara ocupada, no disponible, sin frames, errores de lectura o de
# procesamiento), donde un reintento sí puede funcionar.
_NON_RECOVERABLE: set[str] = {
    "SESSION_STOPPED",
    "CLIENT_DISCONNECTED",
    "SERVICE_SHUTTING_DOWN",
    "SERVICE_SHUTDOWN",
    "STREAM_CLOSED",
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


def is_recoverable(cause: str | None) -> bool:
    """
    ¿Tiene sentido que el cliente reintente ante esta causa de cierre?

    Recuperable (True): condiciones transitorias o de "intente más tarde" —
    cámara ocupada, no disponible, sin frames, errores de lectura o de
    procesamiento—. Reintentar puede funcionar.

    No recuperable (False): cierres deliberados o terminales —un operador detuvo
    la sesión o expulsó al cliente, o el servicio se está apagando—. Reintentar
    en automático no corresponde.

    Una causa desconocida se trata como recuperable: ante algo que aún no
    mapeamos, es más seguro permitir el reintento que bloquearlo. Sin causa
    (None) se trata como no recuperable, por prudencia.
    """
    if cause is None:
        return False
    return cause not in _NON_RECOVERABLE
