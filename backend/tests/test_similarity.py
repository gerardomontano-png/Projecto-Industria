"""
Pruebas de la similitud contra un producto modelo (golden sample).

Sin red ni pesos: el extractor real se reemplaza por uno determinista que usa
la imagen reducida a 8×8 en gris como "vector de características". La última
prueba usa el modelo real solo si sus pesos ya están en la caché de torch.

Ejecutar:
    cd backend
    python -m pytest tests/test_similarity.py -v
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.api.http_errors import SERVICE_UNAVAILABLE_DETAIL
from app.api.routers import similarity as similarity_router
from app.core.config import Settings
from app.services.similarity_service import (
    DEFAULT_FLOOR,
    MAX_GOOD_SAMPLES,
    MIN_MARGIN,
    Calibration,
    SimilarityModelError,
    SimilarityService,
    build_reference,
    cosine,
)

LIMIT = 200_000  # bytes por imagen en estas pruebas


# ── Dobles de prueba ──────────────────────────────────────────────────────────

class FakeExtractor:
    """Vector = imagen en gris reducida a 8×8, desplazada para que sea positiva."""

    def embed(self, image_bgr: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
        return small.astype(np.float32).ravel() + 1.0


class BrokenExtractor:
    def embed(self, image_bgr: np.ndarray) -> np.ndarray:
        raise SimilarityModelError("No se pudo cargar C:\\Users\\servidor\\.cache\\torch\\pesos.pth")


def producto(width: int = 160, height: int = 120, faltante: bool = False, desplazamiento: int = 0) -> np.ndarray:
    """Bandeja sintética: 4 'galletas' claras sobre fondo oscuro."""
    img = np.full((height, width, 3), 40, np.uint8)
    for i in range(4):
        if faltante and i == 2:
            continue
        cx = 25 + i * 37 + desplazamiento
        cv2.circle(img, (cx, height // 2), 14, (200, 200, 200), -1)
    return img


def png(img: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return encoded.tobytes()


@pytest.fixture
def fake_service(monkeypatch) -> SimilarityService:
    service = SimilarityService(extractor_factory=FakeExtractor, model_id="fake")
    monkeypatch.setattr(similarity_router, "similarity_service", service)
    return service


@pytest.fixture
def client(monkeypatch, fake_service) -> TestClient:
    monkeypatch.setattr(main_module, "get_settings", lambda: Settings(max_upload_bytes=LIMIT))
    return TestClient(main_module.create_app())


def post(client, image, reference, goods=(), **params):
    files = [
        ("image", ("pieza.png", png(image), "image/png")),
        ("reference_image", ("modelo.png", png(reference), "image/png")),
    ] + [("good_samples", (f"bueno{i}.png", png(g), "image/png")) for i, g in enumerate(goods)]
    return client.post("/inference/similarity", files=files, params=params)


# ── Escala de coseno a porcentaje ─────────────────────────────────────────────

def test_escala_sin_calibrar_va_del_piso_a_1():
    calibration = Calibration(good_mean=1.0, floor=DEFAULT_FLOOR, samples=0)
    assert not calibration.calibrated
    assert calibration.to_percent(1.0) == 100.0
    assert calibration.to_percent(DEFAULT_FLOOR) == 0.0
    assert calibration.to_percent(0.9) == pytest.approx(80.0)


def test_escala_se_recorta_a_0_y_100():
    calibration = Calibration(good_mean=0.9, floor=0.7, samples=5)
    assert calibration.to_percent(0.99) == 100.0
    assert calibration.to_percent(0.1) == 0.0


def test_el_80_por_ciento_equivale_a_dos_desviaciones_bajo_el_tipico():
    # Con piso a 10 desviaciones, 80 % queda a 2 desviaciones del típico bueno.
    good_mean, std = 0.95, 0.01
    calibration = Calibration(good_mean=good_mean, floor=good_mean - 10 * std, samples=10)
    assert calibration.to_percent(good_mean - 2 * std) == pytest.approx(80.0)


# ── Producto modelo y calibración ─────────────────────────────────────────────

def test_sin_fotos_de_calibracion_usa_la_escala_por_defecto():
    profile = build_reference(np.array([1.0, 0.0]))
    assert profile.calibration == Calibration(1.0, DEFAULT_FLOOR, 0)


def test_con_fotos_identicas_el_margen_no_baja_del_minimo():
    v = np.array([1.0, 2.0, 3.0])
    profile = build_reference(v, [v, v, v])
    assert profile.calibration.samples == 3
    assert profile.calibration.good_mean == pytest.approx(1.0)
    assert profile.calibration.good_mean - profile.calibration.floor == pytest.approx(MIN_MARGIN)


def test_la_calibracion_no_compara_cada_foto_consigo_misma():
    # Dos buenos muy distintos entre sí: si cada uno se comparara contra un
    # prototipo que lo incluye, su parecido saldría inflado.
    ref = np.array([1.0, 0.0])
    goods = [np.array([1.0, 1.0]), np.array([1.0, -1.0])]
    profile = build_reference(ref, goods)
    inflado = np.mean([cosine(ref + goods[0] + goods[1], g) for g in goods])
    assert profile.calibration.good_mean < inflado


# ── Servicio ──────────────────────────────────────────────────────────────────

def test_la_misma_imagen_da_100_por_ciento_y_pasa():
    service = SimilarityService(extractor_factory=FakeExtractor)
    result = service.compare(producto(), producto())
    assert result.similarity_percent == pytest.approx(100.0)
    assert result.passed


def test_un_producto_incompleto_da_menos_que_uno_completo():
    service = SimilarityService(extractor_factory=FakeExtractor)
    goods = [producto(desplazamiento=d) for d in (-1, 0, 1)]
    completo = service.compare(producto(desplazamiento=1), producto(), goods)
    incompleto = service.compare(producto(faltante=True), producto(), goods)
    assert incompleto.similarity_percent < completo.similarity_percent
    assert completo.passed
    assert not incompleto.passed


def test_el_umbral_decide_si_pasa():
    service = SimilarityService(extractor_factory=FakeExtractor)
    result = service.compare(producto(faltante=True), producto())
    assert service.compare(producto(faltante=True), producto(), threshold_percent=0).passed
    assert not service.compare(
        producto(faltante=True), producto(), threshold_percent=result.similarity_percent + 1
    ).passed


def test_el_extractor_se_crea_una_sola_vez():
    creados = []

    def factory():
        creados.append(1)
        return FakeExtractor()

    service = SimilarityService(extractor_factory=factory)
    service.compare(producto(), producto())
    service.compare(producto(), producto())
    assert len(creados) == 1


# ── Endpoint POST /inference/similarity ───────────────────────────────────────

def test_endpoint_misma_imagen(client):
    response = post(client, producto(), producto())
    assert response.status_code == 200
    body = response.json()
    assert body["similarity_percent"] == 100.0
    assert body["passed"] is True
    assert body["threshold_percent"] == 80.0
    assert body["model_id"] == "fake"
    assert body["roi"] is None
    assert body["calibration"]["calibrated"] is False


def test_endpoint_calibra_con_fotos_de_producto_bueno(client):
    goods = [producto(desplazamiento=d) for d in (-1, 0, 1)]
    response = post(client, producto(faltante=True), producto(), goods)
    assert response.status_code == 200
    body = response.json()
    assert body["calibration"]["calibrated"] is True
    assert body["calibration"]["samples"] == 3
    assert body["passed"] is False


def test_endpoint_umbral_personalizado(client):
    response = post(client, producto(faltante=True), producto(), threshold=0)
    assert response.json()["passed"] is True
    assert response.json()["threshold_percent"] == 0.0


def test_endpoint_aplica_la_roi_a_todas_las_imagenes(client):
    # Fuera de la ROI las imágenes difieren, dentro son iguales → 100 %
    image, reference = producto(), producto()
    image[:, 100:] = 255
    response = post(client, image, reference, x1=0, y1=0, x2=90, y2=120)
    assert response.status_code == 200
    assert response.json()["similarity_percent"] == 100.0
    assert response.json()["roi"] == [0, 0, 90, 120]


def test_endpoint_roi_fuera_de_la_imagen_responde_400(client):
    response = post(client, producto(), producto(), x1=0, y1=0, x2=999, y2=999)
    assert response.status_code == 400
    assert response.json()["detail"]["field"] == "roi"


def test_endpoint_imagen_invalida_responde_400(client):
    files = [
        ("image", ("pieza.png", b"no es una imagen", "image/png")),
        ("reference_image", ("modelo.png", png(producto()), "image/png")),
    ]
    response = client.post("/inference/similarity", files=files)
    assert response.status_code == 400
    assert "decodificar" in response.json()["detail"]


def test_endpoint_limita_las_fotos_de_calibracion(client):
    goods = [producto(width=40, height=30)] * (MAX_GOOD_SAMPLES + 1)
    response = post(client, producto(), producto(), goods)
    assert response.status_code == 400
    assert str(MAX_GOOD_SAMPLES) in response.json()["detail"]


def test_endpoint_sin_imagen_de_referencia_responde_422(client):
    files = [("image", ("pieza.png", png(producto()), "image/png"))]
    assert client.post("/inference/similarity", files=files).status_code == 422


def test_endpoint_error_del_modelo_responde_503_sin_detalles_internos(monkeypatch, client):
    broken = SimilarityService(extractor_factory=BrokenExtractor)
    monkeypatch.setattr(similarity_router, "similarity_service", broken)
    response = post(client, producto(), producto())
    assert response.status_code == 503
    assert response.json()["detail"] == SERVICE_UNAVAILABLE_DETAIL
    assert ".cache" not in response.text


def test_endpoint_respeta_el_limite_de_tamano_de_subida(client):
    files = [
        ("image", ("grande.png", b"\x00" * (LIMIT * 3), "image/png")),
        ("reference_image", ("modelo.png", png(producto()), "image/png")),
    ]
    assert client.post("/inference/similarity", files=files).status_code == 413


# ── Modelo real (solo si los pesos ya están descargados) ──────────────────────

_WEIGHTS = Path.home() / ".cache" / "torch" / "hub" / "checkpoints"


@pytest.mark.skipif(
    not any(_WEIGHTS.glob("efficientnet_b0_*.pth")),
    reason="Pesos de EfficientNet-B0 no descargados; la prueba no descarga nada.",
)
def test_modelo_real_distingue_producto_completo_de_bandeja_vacia():
    service = SimilarityService()
    referencia = producto(width=320, height=240)
    completo = service.compare(producto(width=320, height=240, desplazamiento=2), referencia)
    vacia = np.full((240, 320, 3), 40, np.uint8)
    resultado_vacia = service.compare(vacia, referencia)
    assert completo.passed
    assert not resultado_vacia.passed
    assert completo.similarity_percent > resultado_vacia.similarity_percent
