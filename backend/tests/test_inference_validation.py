"""
Validación del modelo de inferencia y sus endpoints (OMC-102).

A diferencia del script de diagnóstico `scripts/validate_yolo.py`, estas son
pruebas de comportamiento reales: afirman y FALLAN cuando algo no se cumple.
Cubren lo que el contrato de inferencia debe garantizar:

  - el modelo se carga una sola vez aunque se pida varias veces (caché);
  - un modelo inexistente o de otra tarea se rechaza como error del cliente;
  - la respuesta incluye `latency_ms` y el bounding box es un objeto {x1,y1,x2,y2};
  - se puede medir el tiempo de inferencia;
  - las credenciales de una fuente no se filtran en los mensajes.

Ningún modelo pesado real ni cámara: la carga de YOLO se simula con dobles, la
latencia HTTP se mide con un servicio falso, y la latencia a nivel de servicio
se mide sobre el backend de diferencia de referencia (solo OpenCV).
"""

from __future__ import annotations

import sys
import time
import types

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.api.routers import inference as inference_router
from app.core.config import Settings
from app.services.inference_service import InferenceRequestError, InferenceService
from app.services.model_registry import ModelRegistry, ModelRegistryError
from app.services.redaction import redact_text

LIMIT = 100_000


def _png(width: int, height: int) -> bytes:
    ok, encoded = cv2.imencode(".png", np.zeros((height, width, 3), dtype=np.uint8))
    assert ok
    return encoded.tobytes()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main_module, "get_settings", lambda: Settings(max_upload_bytes=LIMIT))
    return TestClient(main_module.create_app())


# ─────────────────────────────────────────────────────────────────────────
# El modelo se carga una sola vez (caché del servicio)
# ─────────────────────────────────────────────────────────────────────────

def test_el_modelo_se_carga_una_sola_vez(monkeypatch):
    """
    Pedir el mismo modelo varias veces debe cargarlo UNA sola vez. Se simula
    `ultralytics.YOLO` con un doble que cuenta sus invocaciones.
    """
    llamadas = {"n": 0}
    ultralytics_falso = types.ModuleType("ultralytics")

    def YOLO(weights):  # noqa: N802
        llamadas["n"] += 1
        return object()

    ultralytics_falso.YOLO = YOLO
    monkeypatch.setitem(sys.modules, "ultralytics", ultralytics_falso)

    service = InferenceService(ModelRegistry())
    spec = {"id": "yolo-prueba", "backend": "ultralytics", "config": {"weights": "pesos.pt"}}

    primero = service._load_model(spec)
    segundo = service._load_model(spec)
    tercero = service._load_model(spec)

    assert llamadas["n"] == 1  # cargó una sola vez pese a tres solicitudes
    assert primero is segundo is tercero


# ─────────────────────────────────────────────────────────────────────────
# Errores por modelo ausente o incompatible
# ─────────────────────────────────────────────────────────────────────────

def test_un_modelo_inexistente_es_rechazado():
    service = InferenceService(ModelRegistry())
    with pytest.raises(ModelRegistryError):
        service._resolve("localization", "modelo-que-no-existe")


def test_un_modelo_de_otra_tarea_es_rechazado():
    service = InferenceService(ModelRegistry())
    with pytest.raises(InferenceRequestError):
        service._resolve("ocr", "yolo26n-localization")


# ─────────────────────────────────────────────────────────────────────────
# Contrato de la respuesta: latency_ms + bbox objeto (por el endpoint real)
# ─────────────────────────────────────────────────────────────────────────

class _LocalizadorFalso:
    """Servicio de inferencia de prueba: devuelve una detección con bbox objeto."""

    def localize(self, image, model_id, conf, iou, offset):
        return "modelo-falso", [
            {
                "class_id": 0,
                "class_name": "pieza",
                "confidence": 0.9,
                "bbox": {"x1": 1.0, "y1": 2.0, "x2": 3.0, "y2": 4.0},
            }
        ]


def test_la_respuesta_incluye_latency_ms_y_bbox_objeto(client, monkeypatch):
    monkeypatch.setattr(inference_router, "inference_service", _LocalizadorFalso())

    respuesta = client.post(
        "/inference/localization",
        files={"image": ("a.png", _png(40, 40), "image/png")},
    )

    assert respuesta.status_code == 200
    data = respuesta.json()
    assert "latency_ms" in data and data["latency_ms"] >= 0.0
    bbox = data["detections"][0]["bbox"]
    assert set(bbox.keys()) == {"x1", "y1", "x2", "y2"}  # el bbox es un objeto, no una lista


# ─────────────────────────────────────────────────────────────────────────
# Tiempo de inferencia (a nivel de servicio, sin modelo pesado)
# ─────────────────────────────────────────────────────────────────────────

def test_se_puede_medir_el_tiempo_de_inferencia():
    service = InferenceService(ModelRegistry())
    imagen = np.zeros((48, 64, 3), dtype=np.uint8)
    referencia = np.zeros((48, 64, 3), dtype=np.uint8)

    inicio = time.perf_counter()
    model_id, score, regiones = service.anomaly_reference(
        imagen, referencia, "reference-diff-v1", None
    )
    latencia_ms = (time.perf_counter() - inicio) * 1000.0

    assert model_id == "reference-diff-v1"
    assert isinstance(score, float)
    assert 0.0 <= latencia_ms < 2000.0


# ─────────────────────────────────────────────────────────────────────────
# Protección de información sensible
# ─────────────────────────────────────────────────────────────────────────

def test_las_credenciales_de_la_fuente_no_se_filtran_en_mensajes():
    fuente = "rtsp://admin:secreto123@192.168.1.50/stream"
    publico = redact_text(f"No se pudo cargar el modelo para la fuente {fuente}")
    assert "secreto123" not in publico
    assert "admin" not in publico
    assert "***" in publico


def test_un_token_en_la_url_de_la_fuente_tambien_se_enmascara():
    fuente = "rtsp://camara.local/stream?token=abc123&canal=1"
    publico = redact_text(f"Fallo con la fuente {fuente}")
    assert "abc123" not in publico
    assert "canal=1" in publico  # lo que no es credencial se conserva
