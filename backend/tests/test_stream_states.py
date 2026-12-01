"""
Pruebas de los estados de ciclo de vida del stream (OMC-21).

Dos niveles:

1. Unitarias de la lógica pura (`state_for_cause`, `is_recoverable`): corren
   solas y documentan el contrato de forma legible.
2. De integración del WebSocket real: usan el andamiaje de tests/stream_fakes.py
   (cámara y socket simulados, gestor de cámaras real) para ejercitar
   `serve_camera_stream` de verdad y comprobar que los estados viajan en los
   mensajes, y que al desconectar se libera la sesión y se cierra la cámara.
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


def test_el_cierre_normal_del_slot_es_stopped():
    assert state_for_cause("STREAM_CLOSED") == STATE_STOPPED


def test_el_apagado_del_servicio_es_stopped():
    assert state_for_cause("SERVICE_SHUTTING_DOWN") == STATE_STOPPED
    assert state_for_cause("SERVICE_SHUTDOWN") == STATE_STOPPED


def test_la_expulsion_del_cliente_es_disconnected():
    assert state_for_cause("CLIENT_DISCONNECTED") == STATE_DISCONNECTED


def test_los_fallos_de_camara_y_de_stream_son_error():
    assert state_for_cause("CAMERA_READ_ERROR") == STATE_ERROR
    assert state_for_cause("CAMERA_STALLED") == STATE_ERROR
    assert state_for_cause("CAMERA_UNAVAILABLE") == STATE_ERROR
    assert state_for_cause("CAMERA_NO_FRAMES") == STATE_ERROR
    assert state_for_cause("STREAM_ERROR") == STATE_ERROR


def test_los_rechazos_por_politica_se_muestran_como_error():
    assert state_for_cause("CAMERA_BUSY") == STATE_ERROR
    assert state_for_cause("CAMERA_MISMATCH") == STATE_ERROR


def test_una_causa_desconocida_cae_en_error():
    assert state_for_cause("ALGO_QUE_NO_EXISTE_AUN") == STATE_ERROR


def test_las_etiquetas_son_cadenas_estables_del_contrato():
    assert STATE_CONNECTING == "connecting"
    assert STATE_ACTIVE == "active"
    assert STATE_STOPPED == "stopped"
    assert STATE_DISCONNECTED == "disconnected"
    assert STATE_ERROR == "error"


# ─────────────────────────────────────────────────────────────────────────
# Unitarias — recuperable vs. no recuperable
# ─────────────────────────────────────────────────────────────────────────

def test_lo_transitorio_es_recuperable():
    # El cliente puede reintentar: la condición puede dejar de aplicar.
    assert is_recoverable("CAMERA_BUSY") is True
    assert is_recoverable("CAMERA_UNAVAILABLE") is True
    assert is_recoverable("CAMERA_NO_FRAMES") is True
    assert is_recoverable("CAMERA_READ_ERROR") is True
    assert is_recoverable("CAMERA_STALLED") is True
    assert is_recoverable("STREAM_ERROR") is True


def test_lo_deliberado_o_terminal_no_es_recuperable():
    # Un operador actuó o el servicio se apaga: no tiene sentido reintentar solo.
    assert is_recoverable("SESSION_STOPPED") is False
    assert is_recoverable("CLIENT_DISCONNECTED") is False
    assert is_recoverable("SERVICE_SHUTTING_DOWN") is False
    assert is_recoverable("SERVICE_SHUTDOWN") is False
    assert is_recoverable("STREAM_CLOSED") is False


def test_una_causa_desconocida_se_asume_recuperable():
    assert is_recoverable("ALGO_QUE_NO_EXISTE_AUN") is True


# ─────────────────────────────────────────────────────────────────────────
# Integración — el WebSocket real emite los estados y libera la sesión
# ─────────────────────────────────────────────────────────────────────────

def _marker_infer(frame, roi):
    """Inferencia trivial: una caja fija por frame, para que el stream fluya."""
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


async def test_la_bienvenida_lleva_stream_state_active(manager, cameras):
    stream = _connect(manager)
    await stream.frames(1)  # espera a que el video ya fluya
    bienvenida = stream.ws.json_messages[0]
    assert bienvenida["connected"] is True
    assert bienvenida["stream_state"] == STATE_ACTIVE
    await stream.disconnect()
    await manager.shutdown()


async def test_el_aviso_de_error_lleva_stream_state_y_recoverable(manager, cameras):
    # Forzamos que la apertura de cámara falle: cierre por CAMERA_UNAVAILABLE.
    cameras.fail_next = 1
    failing = _connect(manager)
    await asyncio.wait_for(failing.task, 5)

    aviso = failing.ws.json_messages[0]
    assert aviso["connected"] is False
    assert aviso["error"] == "CAMERA_UNAVAILABLE"
    assert aviso["stream_state"] == STATE_ERROR
    assert aviso["recoverable"] is True  # la cámara podría volver: reintentar tiene sentido
    await manager.shutdown()


async def test_un_stream_que_falla_avisa_error_no_recuperable_de_proceso(manager, cameras):
    # Una inferencia que revienta cierra el stream con STREAM_ERROR.
    def broken(frame, roi):
        raise RuntimeError("modelo caído")

    failing = Stream(manager, infer=broken, control=StreamControl())
    await asyncio.wait_for(failing.task, 5)

    aviso = failing.ws.json_messages[-1]
    assert aviso["error"] == "STREAM_ERROR"
    assert aviso["stream_state"] == STATE_ERROR
    assert aviso["recoverable"] is True  # fallo transitorio del proceso: se puede reintentar
    assert cameras.opened[0].released == 1  # el fallo liberó la cámara
    await manager.shutdown()


async def test_al_desconectar_se_libera_la_sesion_y_la_camara(manager, cameras):
    stream = _connect(manager)
    await stream.frames(3)
    await stream.disconnect()

    assert manager.is_busy is False and manager.session is None
    assert cameras.opened[0].released == 1
    await manager.shutdown()
