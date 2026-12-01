"""
Validación del modelo de inferencia y sus endpoints (OMC-102).

A diferencia del script de diagnóstico `scripts/validate_yolo.py`, estas son
pruebas de comportamiento reales: afirman y FALLAN cuando algo no se cumple (no
"omiten y pasan"). Cubren lo que el contrato de inferencia debe garantizar:

  - el modelo se carga una sola vez aunque se pida varias veces (caché);
  - un modelo inexistente o de otra tarea se rechaza como error del cliente;
  - se puede medir el tiempo de inferencia;
  - las credenciales de una fuente no se filtran en los mensajes.

Ningún modelo pesado real ni cámara: la carga de YOLO se simula con un doble, y
la latencia se mide sobre el backend de diferencia de referencia (solo OpenCV).
"""

from __future__ import annotations

import sys
import time
import types

import numpy as np
import pytest

from app.services.inference_service import (
    InferenceRequestError,
    InferenceService,
)
from app.services.model_registry import ModelRegistry, ModelRegistryError
from app.services.redaction import redact_text


# ─────────────────────────────────────────────────────────────────────────
# El modelo se carga una sola vez (caché del servicio)
# ─────────────────────────────────────────────────────────────────────────

def test_el_modelo_se_carga_una_sola_vez(monkeypatch):
    """
    Pedir el mismo modelo varias veces debe cargarlo UNA sola vez: las demás
    veces se devuelve la instancia cacheada. Se simula `ultralytics.YOLO` con un
    doble que cuenta sus invocaciones, así no hace falta el modelo real.
    """
    llamadas = {"n": 0}
    ultralytics_falso = types.ModuleType("ultralytics")

    def YOLO(weights):  # noqa: N802 (nombre de la librería real)
        llamadas["n"] += 1
        return object()

    ultralytics_falso.YOLO = YOLO
    monkeypatch.setitem(sys.modules, "ultralytics", ultralytics_falso)

    service = InferenceService(ModelRegistry())
    spec = {"id": "yolo-prueba", "backend": "ultralytics", "config": {"weights": "pesos.pt"}}

    primero = service._load_model(spec)
    segundo = service._load_model(spec)
    tercero = service._load_model(spec)

    assert llamadas["n"] == 1  # se cargó una sola vez pese a tres solicitudes
    assert primero is segundo is tercero  # siempre la misma instancia cacheada


# ─────────────────────────────────────────────────────────────────────────
# Errores por modelo ausente o inválido
# ─────────────────────────────────────────────────────────────────────────

def test_un_modelo_inexistente_es_rechazado():
    # El registro no conoce ese id: es un error atribuible al cliente.
    service = InferenceService(ModelRegistry())
    with pytest.raises(ModelRegistryError):
        service._resolve("localization", "modelo-que-no-existe")


def test_un_modelo_de_otra_tarea_es_rechazado():
    # Pedir un modelo de localización para una tarea de OCR debe rechazarse.
    service = InferenceService(ModelRegistry())
    with pytest.raises(InferenceRequestError):
        service._resolve("ocr", "yolo26n-localization")


# ─────────────────────────────────────────────────────────────────────────
# Tiempo de inferencia
# ─────────────────────────────────────────────────────────────────────────

def test_se_puede_medir_el_tiempo_de_inferencia():
    """
    La inferencia debe completar y su tiempo debe ser medible y acotado. Se usa
    el backend de diferencia de referencia (solo OpenCV), que no requiere un
    modelo pesado, con dos imágenes del mismo tamaño.
    """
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
    assert latencia_ms >= 0.0
    assert latencia_ms < 2000.0  # una diferencia de referencia es rápida


# ─────────────────────────────────────────────────────────────────────────
# Protección de información sensible
# ─────────────────────────────────────────────────────────────────────────

def test_las_credenciales_de_la_fuente_no_se_filtran_en_mensajes():
    """
    Un mensaje de error que mencione la fuente de la cámara no debe exponer sus
    credenciales. (En la capa HTTP, además, `to_http_error` responde 503 con un
    texto genérico y registra el detalle solo en el log del servidor; eso se
    cubre en test_inference_http_api.py.)
    """
    fuente = "rtsp://admin:secreto123@192.168.1.50/stream"
    mensaje = f"No se pudo cargar el modelo para la fuente {fuente}"

    publico = redact_text(mensaje)

    assert "secreto123" not in publico
    assert "admin" not in publico
    assert "***" in publico


def test_un_token_en_la_url_de_la_fuente_tambien_se_enmascara():
    fuente = "rtsp://camara.local/stream?token=abc123&canal=1"
    publico = redact_text(f"Fallo con la fuente {fuente}")
    assert "abc123" not in publico
    assert "canal=1" in publico  # lo que no es credencial se conserva
