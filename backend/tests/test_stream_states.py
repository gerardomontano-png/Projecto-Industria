"""
Pruebas del contrato de estados y errores del WebSocket de inferencia — OMC-21.

Validan el contrato sin frontend ni cámara física: un WebSocket falso captura
los mensajes emitidos, y el gestor de cámara es un doble que permite forzar cada
desenlace (reserva exitosa, cámara ocupada, sesión detenida, desconexión).

Criterios cubiertos:
  - El backend emite un estado inicial al abrir la conexión.
  - Los cambios de estado se notifican por el mismo WebSocket.
  - Los errores incluyen código estable, descripción y si son recuperables.
  - Una desconexión o cierre normal libera la sesión y deja el servicio listo.
  - El contrato se valida con pruebas automatizadas, sin frontend ni cámara.
  - Compatible con el ciclo de vida de M07 (OMC-62).

Ejecutar:
    cd backend
    python -m pytest tests/test_stream_states.py -v
"""

from __future__ import annotations

import asyncio
import contextlib

import numpy as np
import pytest

from app.services.camera_session_manager import (
    CameraSession,
    SessionError,
    SessionBusyError,
    SessionCameraError,
)
from app.services.stream_states import (
    ErrorMessage,
    StateMessage,
    StreamState,
    active_message,
    classify_cause,
    connecting_message,
    disconnected_message,
    error_message,
    is_recoverable,
    is_stopped_cause,
    stopped_message,
)


# ── El contrato de estados, aislado ──────────────────────────────────────────

def test_los_cinco_estados_existen():
    assert {s.value for s in StreamState} == {
        "connecting", "active", "stopped", "disconnected", "error"
    }


def test_mensaje_de_estado_tiene_forma_estable():
    msg = connecting_message("0", client_id="c1").to_dict()
    assert msg["type"] == "state"
    assert msg["state"] == "connecting"
    assert msg["description"]
    assert msg["camera_id"] == "0" and msg["client_id"] == "c1"


def test_mensaje_de_error_lleva_codigo_descripcion_y_recuperable():
    msg = error_message("CAMERA_BUSY", "Cámara ocupada", camera_id="0").to_dict()
    assert msg["type"] == "error"
    assert msg["state"] == "error"
    assert msg["code"] == "CAMERA_BUSY"
    assert msg["description"] == "Cámara ocupada"
    assert msg["recoverable"] is True


@pytest.mark.parametrize("code, recuperable", [
    ("CAMERA_BUSY", True),
    ("CAMERA_UNAVAILABLE", True),
    ("CAMERA_STALLED", True),
    ("STREAM_ERROR", False),
    ("DESCONOCIDO", False),       # por defecto, no se asume recuperable
])
def test_recuperabilidad_de_cada_error(code, recuperable):
    assert is_recoverable(code) is recuperable


def test_recuperable_puede_forzarse_explicitamente():
    msg = error_message("X", "y", recoverable=True).to_dict()
    assert msg["recoverable"] is True


@pytest.mark.parametrize("cause, estado", [
    ("SESSION_STOPPED", StreamState.STOPPED),
    ("CLIENT_DISCONNECTED", StreamState.STOPPED),
    ("SERVICE_SHUTDOWN", StreamState.STOPPED),
    ("CAMERA_NO_FRAMES", StreamState.STOPPED),
    ("CAMERA_BUSY", StreamState.ERROR),
    ("STREAM_ERROR", StreamState.ERROR),
])
def test_clasificacion_de_causas_a_estados(cause, estado):
    assert classify_cause(cause) is estado


# ── WebSocket falso y doble del gestor ───────────────────────────────────────

class FakeWebSocket:
    """WebSocket falso que captura los mensajes y simula al cliente."""

    def __init__(self, disconnect_after: int | None = None):
        self.accepted = False
        self.sent_json: list[dict] = []
        self.sent_bytes = 0
        self.close_code: int | None = None
        self._disconnect_after = disconnect_after
        self._received = 0
        self._disconnect = asyncio.Event()

    async def accept(self):
        self.accepted = True

    async def send_json(self, data):
        self.sent_json.append(data)

    async def send_bytes(self, data):
        self.sent_bytes += 1
        # El cliente se desconecta tras recibir N frames, si se configuró
        if self._disconnect_after is not None and self.sent_bytes >= self._disconnect_after:
            self._disconnect.set()

    async def receive(self):
        await self._disconnect.wait()
        return {"type": "websocket.disconnect", "code": 1000}

    async def close(self, code=1000):
        self.close_code = code

    def disconnect(self):
        self._disconnect.set()

    # Atajos para leer los mensajes por tipo/estado
    def states(self):
        return [m for m in self.sent_json if m.get("type") == "state"]

    def errors(self):
        return [m for m in self.sent_json if m.get("type") == "error"]

    def last_state(self):
        estados = self.states()
        return estados[-1]["state"] if estados else None


class FakeManager:
    """Doble del gestor de cámara: controla el desenlace de acquire."""

    state = type("S", (), {"value": "streaming"})()

    def __init__(self, acquire_error: SessionError | None = None):
        self._acquire_error = acquire_error
        self.session: CameraSession | None = None
        self.released: list[str] = []

    async def acquire(self, camera_id, client_id):
        if self._acquire_error is not None:
            raise self._acquire_error
        # El CameraSession real exige camera_id y capture; en la prueba no se
        # abren cámaras, así que capture=None (nada en el flujo lo usa).
        self.session = CameraSession(camera_id=camera_id, capture=None)
        return self.session

    async def release(self, client_id):
        self.released.append(client_id)


def _frame():
    return np.zeros((8, 8, 3), dtype=np.uint8)


async def _serve(ws, manager, infer=None):
    from app.services.stream_runner import serve_camera_stream
    await serve_camera_stream(ws, manager, "0", "listo", infer=infer)


# ── Estado inicial y transición a activo ─────────────────────────────────────

def test_emite_connecting_al_abrir_y_active_al_reservar():
    async def escenario():
        ws = FakeWebSocket()
        manager = FakeManager()
        # Arranca la sesión; luego el cliente se va para que termine
        task = asyncio.create_task(_serve(ws, manager))
        await asyncio.sleep(0.02)
        # Publicar un frame para que haya algo que enviar
        manager.session.frames.publish(_frame(), 0.0)
        await asyncio.sleep(0.02)
        ws.disconnect()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=2)
        return ws

    ws = asyncio.run(escenario())
    estados = [m["state"] for m in ws.states()]
    assert estados[0] == "connecting"       # estado inicial al abrir
    assert "active" in estados              # pasó a activo tras reservar
    assert ws.accepted is True


def test_el_estado_active_conserva_los_campos_de_m07():
    """Compatibilidad: el mensaje `active` sigue trayendo lo que M07 enviaba."""
    async def escenario():
        ws = FakeWebSocket()
        manager = FakeManager()
        task = asyncio.create_task(_serve(ws, manager))
        await asyncio.sleep(0.02)
        ws.disconnect()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=2)
        return ws

    ws = asyncio.run(escenario())
    active = [m for m in ws.states() if m["state"] == "active"][0]
    assert active["connected"] is True
    assert active["started_by"] == "client"
    assert active["lifecycle_state"] == "streaming"
    assert "client_id" in active


# ── Desconexión del cliente ──────────────────────────────────────────────────

def test_desconexion_del_cliente_emite_disconnected_y_libera_la_sesion():
    async def escenario():
        ws = FakeWebSocket()
        manager = FakeManager()
        task = asyncio.create_task(_serve(ws, manager))
        await asyncio.sleep(0.02)
        manager.session.frames.publish(_frame(), 0.0)
        await asyncio.sleep(0.02)
        ws.disconnect()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=2)
        return ws, manager

    ws, manager = asyncio.run(escenario())
    assert ws.last_state() == "disconnected"       # último estado
    assert len(manager.released) == 1              # la sesión se liberó
    # Deja el servicio listo: el gestor quedó sin sesión retenida por este cliente


# ── Cierre ordenado por el servidor (stopped) ────────────────────────────────

def test_sesion_detenida_emite_stopped_y_libera():
    async def escenario():
        ws = FakeWebSocket()
        manager = FakeManager()
        task = asyncio.create_task(_serve(ws, manager))
        await asyncio.sleep(0.02)
        # El servidor cierra el slot con causa de cierre ordenado
        manager.session.frames.close("La sesión fue detenida.", code="SESSION_STOPPED")
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=2)
        return ws, manager

    ws, manager = asyncio.run(escenario())
    estados = [m["state"] for m in ws.states()]
    assert "stopped" in estados
    stopped = [m for m in ws.states() if m["state"] == "stopped"][0]
    assert stopped["cause"] == "SESSION_STOPPED"
    assert ws.close_code == 1000                   # cierre normal (M07)
    assert len(manager.released) == 1              # servicio liberado


def test_camara_sin_frames_es_un_cierre_ordenado():
    async def escenario():
        ws = FakeWebSocket()
        manager = FakeManager()
        task = asyncio.create_task(_serve(ws, manager))
        await asyncio.sleep(0.02)
        manager.session.frames.close("La cámara dejó de enviar frames.", code="CAMERA_NO_FRAMES")
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=2)
        return ws

    ws = asyncio.run(escenario())
    assert ws.last_state() == "stopped"            # fin normal, no error


# ── Errores ──────────────────────────────────────────────────────────────────

def test_camara_ocupada_emite_error_recuperable():
    async def escenario():
        ws = FakeWebSocket()
        manager = FakeManager(acquire_error=SessionBusyError())
        await _serve(ws, manager)
        return ws

    ws = asyncio.run(escenario())
    errores = ws.errors()
    assert len(errores) == 1
    assert errores[0]["code"] == "CAMERA_BUSY"
    assert errores[0]["recoverable"] is True
    assert errores[0]["state"] == "error"
    assert ws.close_code == 1008                   # código de política (M07)


def test_fallo_de_inferencia_emite_error_no_recuperable():
    def infer_que_falla(frame):
        raise RuntimeError("el modelo reventó")

    async def escenario():
        ws = FakeWebSocket()
        manager = FakeManager()
        task = asyncio.create_task(_serve(ws, manager, infer=infer_que_falla))
        await asyncio.sleep(0.02)
        manager.session.frames.publish(_frame(), 0.0)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=2)
        return ws

    ws = asyncio.run(escenario())
    errores = ws.errors()
    assert len(errores) == 1
    assert errores[0]["code"] == "STREAM_ERROR"
    assert errores[0]["recoverable"] is False
    assert ws.close_code == 1011


# ── Compatibilidad con M07: los códigos de cierre no cambian ─────────────────

def test_los_codigos_de_cierre_de_m07_se_conservan():
    casos = [
        (SessionBusyError(), 1008),
        (SessionCameraError(), 1000),
    ]
    for error, codigo in casos:
        async def escenario(e=error):
            ws = FakeWebSocket()
            manager = FakeManager(acquire_error=e)
            await _serve(ws, manager)
            return ws
        ws = asyncio.run(escenario())
        assert ws.close_code == codigo
