"""
Fixtures compartidas para la suite de pruebas del backend.

[E00] Infraestructura de pruebas aisladas: ninguna prueba de este árbol
debe abrir una cámara física, cargar un modelo real, ni acceder a la red.
"""

from __future__ import annotations

import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _saltar_connecting_en_tests_ws(monkeypatch):
    """
    OMC-21: el stream emite ahora `connecting` como PRIMER mensaje del WebSocket.
    Las pruebas existentes esperan que el primer `receive_json()` sea la
    bienvenida (o el rechazo), no el `connecting`. En vez de tocar decenas de
    pruebas, aquí se envuelve `receive_json()` del cliente de prueba para que
    descarte de forma transparente ese primer `connecting` y entregue el
    siguiente mensaje. Las pruebas que validan explícitamente el `connecting`
    (ver test_stream_states.py) usan el socket falso y `all_json_messages`, así
    que no pasan por aquí.
    """
    try:
        from starlette.testclient import WebSocketTestSession
    except Exception:
        return
    original = WebSocketTestSession.receive_json

    def receive_json(self, mode: str = "text"):
        data = original(self, mode)
        if isinstance(data, dict) and data.get("stream_state") == "connecting":
            return original(self, mode)
        return data

    monkeypatch.setattr(WebSocketTestSession, "receive_json", receive_json)


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    """
    Limpia el caché de `get_settings()` antes y después de cada prueba.

    `get_settings` está decorado con `@lru_cache` (ver app/core/config.py),
    así que una vez resuelto queda fijo durante todo el proceso. Sin este
    fixture, una prueba que sobrescribe una variable de entorno con
    `monkeypatch.setenv(...)` podría ver el valor cacheado de una prueba
    anterior en vez del suyo — o, peor, contaminar las pruebas que corran
    después de ella. Al ser `autouse=True`, se aplica a toda la suite sin
    que cada test tenga que pedirlo explícitamente.
    """
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
