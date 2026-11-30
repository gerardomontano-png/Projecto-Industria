"""
Pruebas del contrato observable del servicio de inferencia — J-BACKEND.

Validan el contrato SIN modelo real ni cámara, usando dobles de prueba: un
`InferenceService` falso que devuelve detecciones fijas o lanza errores a
voluntad, y el ciclo de vida con el `SimulatedInferenceEngine` de E01/E02. Una
validación del modelo YOLO real, reproducible, vive aparte en
`scripts/validate_yolo.py` (se corre cuando ultralytics está instalado).

Criterios cubiertos:
  - El backend carga el modelo una sola vez y reporta su disponibilidad.
  - Los endpoints de estado e inferencia responden con estructuras estables.
  - Un modelo ausente o inválido produce un error controlado y comprensible.
  - La inferencia devuelve clase, confianza y bounding boxes en el contrato.
  - Se registra el tiempo de inferencia sin exponer información sensible.

Ejecutar:
    cd backend
    python -m pytest tests/test_inference_contract.py -v
"""

from __future__ import annotations

import io

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routers import inference as inference_router
from app.api.routers import inference_status as status_router
from app.services.inference_contract import (
    ERROR_INFERENCE_FAILED,
    ERROR_MODEL_NOT_FOUND,
    ERROR_MODEL_UNAVAILABLE,
    InferenceStatus,
    scrub_message,
)
from app.services.inference_service import InferenceError
from app.services.inference_status import classify_inference_error
from app.services.model_registry import ModelRegistryError


# ── Dobles de prueba ─────────────────────────────────────────────────────────

class FakeRegistry:
    """Registro falso con un modelo por defecto por tarea."""

    def __init__(self):
        self._defaults = {
            "localization": "yolo26n-localization",
            "classification": "effnet-b0",
            "ocr": "paddleocr-es",
            "anomaly": "refdiff-v1",
        }

    def default_for(self, task):
        if task not in self._defaults:
            raise ModelRegistryError(f"No hay modelos para la tarea: {task}")
        return {"id": self._defaults[task], "task": task}


class FakeInferenceService:
    """
    Doble del servicio de inferencia: no carga YOLO. Devuelve una detección
    fija o lanza el error que la prueba configure.
    """

    def __init__(self):
        self.registry = FakeRegistry()
        self.localize_error = None
        self.load_count = 0

    def list_models(self):
        return [
            {"id": "yolo26n-localization", "task": "localization", "backend": "ultralytics",
             "default": True, "enabled": True, "available": True, "loaded": self.load_count > 0,
             "config": {"weights": "C:/modelos/yolo26n.pt"}},   # config NO debe salir
            {"id": "yolo26s-localization", "task": "localization", "backend": "ultralytics",
             "default": False, "enabled": True, "available": False, "loaded": False, "config": {}},
        ]

    def localize(self, image, model_id, conf, iou, offset=(0, 0)):
        self.load_count += 1
        if self.localize_error is not None:
            raise self.localize_error
        selected = model_id or "yolo26n-localization"
        detections = [
            {"class_id": 0, "class_name": "pieza", "confidence": 0.93,
             "bbox": {"x1": 10.0, "y1": 20.0, "x2": 110.0, "y2": 160.0}},
            {"class_id": 2, "class_name": "tornillo", "confidence": 0.71,
             "bbox": {"x1": 200.0, "y1": 50.0, "x2": 240.0, "y2": 90.0}},
        ]
        return selected, detections


class FakeLifecycle:
    """Doble del ciclo de vida: estado configurable."""

    def __init__(self, state="available", last_error=None):
        self._state = type("S", (), {"value": state})()
        self._last_error = last_error
        self.state = self._state
        self.last_error = last_error

    def get_status(self):
        return type("St", (), {"state": self._state, "last_error": self._last_error})()


def png_bytes(width=64, height=48) -> bytes:
    """Una imagen PNG mínima y válida, para los endpoints que reciben archivo."""
    import cv2
    img = np.zeros((height, width, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


@pytest.fixture
def fake_service():
    return FakeInferenceService()


@pytest.fixture
def client(monkeypatch, fake_service):
    """App con los routers reales, pero el servicio de inferencia es un doble."""
    monkeypatch.setattr(inference_router, "inference_service", fake_service)
    monkeypatch.setattr(status_router, "inference_service", fake_service)

    app = FastAPI()
    app.state.inference_lifecycle = FakeLifecycle(state="available")
    app.include_router(inference_router.router)
    app.include_router(status_router.router)
    return TestClient(app)


# ── Estado: disponibilidad del modelo ────────────────────────────────────────

def test_estado_reporta_disponibilidad(client):
    r = client.get("/inference/status")
    assert r.status_code == 200
    body = r.json()

    assert body["service_state"] == "available"
    assert body["ready"] is True
    assert body["default_models"]["localization"] == "yolo26n-localization"
    assert len(body["models"]) == 2


def test_estado_no_expone_la_configuracion_de_los_modelos(client):
    r = client.get("/inference/status")
    body = r.json()
    # La ruta de los pesos no debe aparecer en ninguna parte del estado
    import json
    texto = json.dumps(body)
    assert "config" not in texto
    assert "yolo26n.pt" not in texto
    assert "C:/modelos" not in texto


def test_estado_cuando_el_servicio_esta_cargando(monkeypatch, fake_service):
    monkeypatch.setattr(status_router, "inference_service", fake_service)
    app = FastAPI()
    app.state.inference_lifecycle = FakeLifecycle(state="loading")
    app.include_router(status_router.router)
    client = TestClient(app)

    body = client.get("/inference/status").json()
    assert body["service_state"] == "loading"
    assert body["ready"] is False


def test_estado_sin_ciclo_de_vida_no_se_cae(monkeypatch, fake_service):
    monkeypatch.setattr(status_router, "inference_service", fake_service)
    app = FastAPI()  # sin app.state.inference_lifecycle
    app.include_router(status_router.router)
    client = TestClient(app)

    body = client.get("/inference/status").json()
    assert body["ready"] is False
    assert body["service_state"] == "not_initialized"


# ── Inferencia: estructura estable ───────────────────────────────────────────

def test_localizacion_devuelve_clase_confianza_y_bbox(client):
    r = client.post(
        "/inference/localization",
        files={"image": ("f.png", png_bytes(), "image/png")},
    )
    assert r.status_code == 200
    body = r.json()

    assert body["task"] == "localization"
    assert body["model_id"] == "yolo26n-localization"
    assert body["image_width"] == 64 and body["image_height"] == 48
    assert len(body["detections"]) == 2
    d = body["detections"][0]
    assert set(d) == {"class_id", "class_name", "confidence", "bbox"}
    assert d["class_name"] == "pieza"
    assert 0.0 <= d["confidence"] <= 1.0
    assert d["bbox"] == {"x1": 10.0, "y1": 20.0, "x2": 110.0, "y2": 160.0}

def test_la_respuesta_incluye_el_tiempo_de_inferencia(client):
    r = client.post(
        "/inference/localization",
        files={"image": ("f.png", png_bytes(), "image/png")},
    )
    body = r.json()
    assert "latency_ms" in body
    assert isinstance(body["latency_ms"], (int, float))
    assert body["latency_ms"] >= 0


# ── Errores controlados y comprensibles ──────────────────────────────────────

def test_modelo_inexistente_da_error_controlado(client, fake_service):
    fake_service.localize_error = ModelRegistryError("Modelo no registrado: fantasma")
    r = client.post(
        "/inference/localization",
        params={"model_id": "fantasma"},
        files={"image": ("f.png", png_bytes(), "image/png")},
    )
    assert r.status_code == 404
    body = r.json()["detail"]
    assert body["error"] == ERROR_MODEL_NOT_FOUND
    assert "fantasma" in body["message"]
    assert body["model_id"] == "fantasma"


def test_backend_no_disponible_da_503(client, fake_service):
    fake_service.localize_error = InferenceError(
        "No se pudo cargar yolo26n-localization: No module named 'ultralytics'")
    r = client.post(
        "/inference/localization",
        files={"image": ("f.png", png_bytes(), "image/png")},
    )
    assert r.status_code == 503
    assert r.json()["detail"]["error"] == ERROR_MODEL_UNAVAILABLE


def test_fallo_de_inferencia_da_502(client, fake_service):
    fake_service.localize_error = InferenceError("Falló la inferencia de localización: CUDA error")
    r = client.post(
        "/inference/localization",
        files={"image": ("f.png", png_bytes(), "image/png")},
    )
    assert r.status_code == 502
    assert r.json()["detail"]["error"] == ERROR_INFERENCE_FAILED


def test_el_mensaje_de_error_no_expone_rutas_ni_pesos(client, fake_service):
    fake_service.localize_error = InferenceError(
        "No se pudo cargar: falta C:/modelos/secretos/yolo26n.pt en el servidor")
    r = client.post(
        "/inference/localization",
        files={"image": ("f.png", png_bytes(), "image/png")},
    )
    mensaje = r.json()["detail"]["message"]
    assert "C:/modelos" not in mensaje
    assert "yolo26n.pt" not in mensaje
    assert "<ruta oculta>" in mensaje or "<pesos>" in mensaje


# ── scrub_message y clasificación, aislados ──────────────────────────────────

@pytest.mark.parametrize(
    "crudo, prohibido",
    [
        ("falta C:/pesos/model.pt", "C:/pesos"),
        ("error en /home/user/app/weights/best.onnx", "/home/user"),
        ("timeout en rtsp://admin:clave@10.0.0.5/s", "clave"),
        ("no se encontró yolo26n.pt", "yolo26n.pt"),
    ],
)
def test_scrub_message_oculta_lo_sensible(crudo, prohibido):
    limpio = scrub_message(crudo)
    assert prohibido not in limpio


def test_scrub_message_conserva_lo_util():
    limpio = scrub_message("Modelo no registrado: fantasma")
    assert "fantasma" in limpio  # el nombre del modelo sí es útil y no es sensible


def test_clasificacion_de_errores():
    assert classify_inference_error(ModelRegistryError("x")).error == ERROR_MODEL_NOT_FOUND
    assert classify_inference_error(
        InferenceError("La localización requiere un backend compatible.")
    ).error == ERROR_MODEL_UNAVAILABLE
    assert classify_inference_error(
        InferenceError("Falló la inferencia OCR: boom")
    ).error == ERROR_INFERENCE_FAILED


# ── Carga única (criterio 1) a nivel de ciclo de vida ────────────────────────

def test_el_ciclo_de_vida_carga_una_sola_vez():
    """Verifica el criterio de carga única con el motor simulado de E01/E02."""
    import asyncio

    from app.services.inference_engine import SimulatedInferenceEngine
    from app.services.inference_lifecycle import InferenceEngineLifecycle

    engine = SimulatedInferenceEngine()
    cargas = {"n": 0}
    load_original = engine.load

    def contar_load():
        cargas["n"] += 1
        load_original()

    engine.load = contar_load
    lifecycle = InferenceEngineLifecycle(engine)

    async def escenario():
        # Varias inicializaciones, incluidas concurrentes
        await lifecycle.initialize()
        await asyncio.gather(*(lifecycle.initialize() for _ in range(5)))
        estado = lifecycle.get_status().state.value
        await lifecycle.shutdown()
        return estado

    estado = asyncio.run(escenario())
    assert estado == "available"
    assert cargas["n"] == 1   # cargó una sola vez pese a 6 llamadas
