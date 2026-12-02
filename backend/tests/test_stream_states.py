"""
Estados de ciclo de vida del stream (OMC-21).

Dos niveles:

1. Unitarias de la lógica pura (`state_for_cause`, `is_recoverable`).
2. De integración del WebSocket real (andamiaje de tests/stream_fakes.py): validan
   las transiciones COMPLETAS —connecting → active, y connecting → error— que
   viajan por el mismo socket, el campo `recoverable`, y la liberación de la
   sesión al desconectar.
"""

from __future__ import annotations

import asyncio

from app.services.stream_control import StreamControl
from app.services.stream_states import (
    STATE_ACTIVE,
    STATE_CONNECTING,
    STATE_DISCONNECTED,
    STATE_ERROR,
    STATE_STOPPED,
    is_recoverable,
    state_for_cause,
)
from tests.stream_fakes import Stream, cameras, manager  # noqa: F401


# ─────────────────────────────────────────────────────────────────────────
# Unitarias — mapeo de causa a estado
# ─────────────────────────────────────────────────────────────────────────

def test_un_operador_que_detiene_la_sesion_es_stopped():
    assert state_for_cause("SESSION_STOPPED") == STATE_STOPPED


def test_el_apagado_del_servicio_y_el_cierre_normal_son_stopped():
    assert state_for_cause("STREAM_CLOSED") == STATE_STOPPED
    assert state_for_cause("SERVICE_SHUTTING_DOWN") == STATE_STOPPED
    assert state_for_cause("SERVICE_SHUTDOWN") == STATE_STOPPED


def test_la_expulsion_del_cliente_es_disconnected():
    assert state_for_cause("CLIENT_DISCONNECTED") == STATE_DISCONNECTED


def test_los_fallos_y_rechazos_son_error():
    for causa in ("CAMERA_READ_ERROR", "CAMERA_STALLED", "CAMERA_UNAVAILABLE",
                  "CAMERA_NO_FRAMES", "STREAM_ERROR", "CAMERA_BUSY", "CAMERA_MISMATCH"):
        assert state_for_cause(causa) == STATE_ERROR


def test_una_causa_desconocida_cae_en_error():
    assert state_for_cause("ALGO_QUE_NO_EXISTE_AUN") == STATE_ERROR


def test_las_etiquetas_son_cadenas_estables_del_contrato():
    assert (STATE_CONNECTING, STATE_ACTIVE, STATE_STOPPED, STATE_DISCONNECTED, STATE_ERROR) == (
        "connecting", "active", "stopped", "disconnected", "error",
    )


# ─────────────────────────────────────────────────────────────────────────
# Unitarias — recuperable vs. no recuperable
# ─────────────────────────────────────────────────────────────────────────

def test_las_condiciones_de_disponibilidad_son_recuperables():
    assert is_recoverable("CAMERA_BUSY") is True
    assert is_recoverable("CAMERA_MISMATCH") is True
    assert is_recoverable("CAMERA_UNAVAILABLE") is True
    assert is_recoverable("CAMERA_NO_FRAMES") is True


def test_stream_error_y_desconocidos_no_son_recuperables():
    # Regla explícita del LT: errores internos y causas desconocidas no se reintentan.
    assert is_recoverable("STREAM_ERROR") is False
    assert is_recoverable("ALGO_QUE_NO_EXISTE_AUN") is False
    assert is_recoverable(None) is False


def test_lo_deliberado_o_terminal_no_es_recuperable():
    assert is_recoverable("SESSION_STOPPED") is False
    assert is_recoverable("CLIENT_DISCONNECTED") is False
    assert is_recoverable("SERVICE_SHUTDOWN") is False
    assert is_recoverable("STREAM_CLOSED") is False
    assert is_recoverable("CAMERA_READ_ERROR") is False
    assert is_recoverable("CAMERA_STALLED") is False


# ─────────────────────────────────────────────────────────────────────────
# Integración — transiciones completas por el WebSocket real
# ─────────────────────────────────────────────────────────────────────────

def _marker_infer(frame, roi):
    return [
        {
            "class_id": int(frame[0, 0, 0]),
            "class_name": "marker",
            "confidence": 1.0,
            "bbox": {"x1": 0, "y1": 0, "x2": 5, "y2": 5},
        }
    ]


def _connect(manager, **kwargs) -> Stream:
    return Stream(manager, infer=_marker_infer, control=StreamControl(), **kwargs)


async def test_transicion_connecting_luego_active(manager, cameras):
    stream = _connect(manager)
    await stream.frames(1)  # espera a que el video fluya

    todos = stream.ws.all_json_messages
    assert todos[0]["stream_state"] == STATE_CONNECTING  # PRIMER mensaje
    assert todos[0]["connected"] is False
    activos = [m for m in todos if m.get("stream_state") == STATE_ACTIVE]
    assert activos and activos[0]["connected"] is True   # luego, active

    await stream.disconnect()
    await manager.shutdown()


async def test_el_primer_mensaje_incluye_type_y_state_para_el_frontend(manager, cameras):
    # El frontend reconoce `type`/`state`; sin ellos leía `connected: false`
    # como un error. El primer mensaje debe traer ambos, además de `stream_state`.
    stream = _connect(manager)
    await stream.frames(1)

    primero = stream.ws.all_json_messages[0]
    assert primero["type"] == "state"
    assert primero["state"] == STATE_CONNECTING
    assert primero["stream_state"] == STATE_CONNECTING
    assert primero["connected"] is False

    await stream.disconnect()
    await manager.shutdown()


async def test_transicion_connecting_luego_error_recuperable(manager, cameras):
    # Si la apertura de la cámara falla, la secuencia es connecting → error.
    cameras.fail_next = 1
    failing = _connect(manager)
    await asyncio.wait_for(failing.task, 5)

    todos = failing.ws.all_json_messages
    assert todos[0]["stream_state"] == STATE_CONNECTING
    aviso = todos[-1]
    assert aviso["connected"] is False
    assert aviso["error"] == "CAMERA_UNAVAILABLE"
    assert aviso["stream_state"] == STATE_ERROR
    assert aviso["recoverable"] is True  # la cámara podría volver

    await manager.shutdown()


async def test_un_error_interno_del_stream_no_es_recuperable(manager, cameras):
    def broken(frame, roi):
        raise RuntimeError("modelo caído")

    failing = Stream(manager, infer=broken, control=StreamControl())
    await asyncio.wait_for(failing.task, 5)

    aviso = failing.ws.all_json_messages[-1]
    assert aviso["error"] == "STREAM_ERROR"
    assert aviso["stream_state"] == STATE_ERROR
    assert aviso["recoverable"] is False  # error interno: no se reintenta
    assert cameras.opened[0].released == 1

    await manager.shutdown()


async def test_al_desconectar_se_libera_la_sesion_y_la_camara(manager, cameras):
    stream = _connect(manager)
    await stream.frames(3)
    await stream.disconnect()

    assert manager.is_busy is False and manager.session is None
    assert cameras.opened[0].released == 1

    await manager.shutdown()
