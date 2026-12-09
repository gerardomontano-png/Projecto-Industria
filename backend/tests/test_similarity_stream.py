"""
Inspección en vivo por producto modelo (/ws/similarity-stream), sin hardware.

- Detector de paso de producto (ProductPassTracker) con lecturas sintéticas.
- Stream: una inferencia puede agregar datos propios al mensaje del frame.
- WebSocket completo: base SQLite temporal con un programa, cámara simulada que
  alterna "pasa un producto" y "banda vacía", y extractor determinista.

Ejecutar:
    cd backend
    python -m pytest tests/test_similarity_stream.py -v
"""

from __future__ import annotations

import asyncio

import cv2
import numpy as np
import pytest

from app.api.routers import similarity as similarity_router
from app.db.base import Base
from app.db.config import get_database_settings
from app.db.session import dispose_engine, init_engine, session_scope
from app.services import camera_session_manager as csm_module
from app.services import inspection_program_service as programs
from app.services import similarity_service as similarity_module
from app.services.camera_session_manager import CameraSessionManager
from app.services.inspection_program_service import UploadedImage
from app.services.product_pass import ProductPassTracker
from app.services.similarity_service import SimilarityService
from app.services.stream_runner import InferOutput
from tests.stream_fakes import FakeWebSocket, Stream, cameras, manager, wait_until  # noqa: F401


# ── Detector de paso de producto ──────────────────────────────────────────────

def lecturas(tracker: ProductPassTracker, valores: list[float]):
    return [tracker.update(v, now=float(i)) for i, v in enumerate(valores)]


def test_la_presencia_por_defecto_cuenta_productos_muy_defectuosos():
    # Bandeja con 3 faltantes (~27 %) entre banda vacía (0 %): debe contarse y no cumplir
    tracker = ProductPassTracker(threshold_percent=80)
    lecturas(tracker, [0, 0, 25, 27, 26, 0, 0])
    assert tracker.last_product is not None
    assert tracker.last_product.passed is False


def test_un_producto_que_pasa_da_su_maximo_como_resultado():
    tracker = ProductPassTracker(threshold_percent=80, presence_percent=50)
    resultados = lecturas(tracker, [0, 0, 60, 85, 92, 88, 70, 10, 5, 0])
    terminados = [r for r in resultados if r is not None]
    assert len(terminados) == 1
    assert terminados[0].similarity_percent == 92
    assert terminados[0].passed is True
    assert terminados[0].index == 1
    assert tracker.last_product == terminados[0]


def test_un_producto_que_no_alcanza_el_umbral_no_cumple():
    tracker = ProductPassTracker(threshold_percent=80, presence_percent=50)
    lecturas(tracker, [0, 55, 70, 72, 65, 0, 0])
    assert tracker.last_product is not None
    assert tracker.last_product.similarity_percent == 72
    assert tracker.last_product.passed is False


def test_una_lectura_suelta_no_cuenta_como_producto():
    tracker = ProductPassTracker(threshold_percent=80, presence_percent=50)
    lecturas(tracker, [0, 95, 0, 0, 0])
    assert tracker.last_product is None
    assert tracker.present is False


def test_un_valor_que_oscila_en_el_limite_no_cuenta_productos_de_mas():
    # Presencia 50 y margen de salida 5: 47 no alcanza para salir
    tracker = ProductPassTracker(threshold_percent=80, presence_percent=50)
    lecturas(tracker, [60, 60, 47, 52, 47, 49, 51, 47])
    assert tracker.products_counted == 0
    assert tracker.present is True


def test_varios_productos_se_cuentan_en_orden():
    tracker = ProductPassTracker(threshold_percent=80, presence_percent=50)
    lecturas(tracker, [90, 95, 0, 0, 70, 75, 0, 0, 85, 88, 0, 0])
    assert tracker.products_counted == 3
    assert tracker.last_product.index == 3
    assert tracker.last_product.passed is True


def test_snapshot_informa_el_estado_actual():
    tracker = ProductPassTracker(threshold_percent=80, presence_percent=50)
    lecturas(tracker, [60, 70])
    snapshot = tracker.snapshot()
    assert snapshot["present"] is True
    assert snapshot["current_peak_percent"] == 70
    assert snapshot["last_product"] is None


# ── Stream: datos extra por frame ─────────────────────────────────────────────

async def test_una_inferencia_puede_agregar_datos_al_mensaje_del_frame(manager):
    def infer(frame):
        return InferOutput(detections=[], extra={"marca": int(frame[0, 0, 0])})

    stream = Stream(manager, infer=infer)
    frames = await stream.frames(3)
    inferidos = [(meta, gray) for meta, gray in frames if meta["detections_status"] == "ok"]
    assert inferidos
    for meta, gray in inferidos:
        assert abs(meta["marca"] - gray) <= 4  # los datos son del MISMO frame
    await stream.disconnect()
    await manager.shutdown()


async def test_una_inferencia_que_devuelve_lista_sigue_igual(manager):
    stream = Stream(manager, infer=lambda frame: [])
    frames = await stream.frames(2)
    assert all("marca" not in meta for meta, _ in frames)
    await stream.disconnect()
    await manager.shutdown()


# ── WebSocket /ws/similarity-stream ───────────────────────────────────────────

class FakeExtractor:
    def embed(self, image_bgr: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA).astype(np.float32).ravel() + 1.0


def producto(faltante: bool = False, desplazamiento: int = 0) -> np.ndarray:
    img = np.full((120, 160, 3), 40, np.uint8)
    for i in range(4):
        if faltante and i == 2:
            continue
        cv2.circle(img, (25 + i * 37 + desplazamiento, 60), 14, (200, 200, 200), -1)
    return img


def png(img: np.ndarray) -> bytes:
    return cv2.imencode(".png", img)[1].tobytes()


class LineaDeProduccion:
    """Cámara simulada: `con_producto` lecturas de producto y `vacias` de banda vacía, en ciclo."""

    def __init__(self, pieza: np.ndarray, con_producto: int = 8, vacias: int = 8) -> None:
        self.pieza = pieza
        self.ciclo = con_producto + vacias
        self.con_producto = con_producto
        self.reads = 0
        self.released = 0

    def read_frame(self):
        self.reads += 1
        if (self.reads - 1) % self.ciclo < self.con_producto:
            return self.pieza.copy()
        return np.full_like(self.pieza, 40)

    def release(self) -> None:
        self.released += 1

    @property
    def is_opened(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_URL", f"sqlite+pysqlite:///{tmp_path / 'vivo.db'}")
    get_database_settings.cache_clear()
    Base.metadata.create_all(init_engine(force=True))
    yield
    dispose_engine()
    get_database_settings.cache_clear()


@pytest.fixture(autouse=True)
def fake_similarity(monkeypatch):
    service = SimilarityService(extractor_factory=FakeExtractor, model_id="fake-v1")
    monkeypatch.setattr(similarity_module, "similarity_service", service)
    return service


def crear_programa(activo: bool = True, nombre: str = "Galletas", **kwargs) -> str:
    with session_scope() as session:
        program = programs.create_program(
            session,
            name=nombre,
            reference=UploadedImage(png(producto()), "image/png"),
            good_samples=[UploadedImage(png(producto(desplazamiento=d)), "image/png") for d in (-1, 0, 1)],
            **kwargs,
        )
        if activo:
            programs.activate_program(session, program.id)
        return program.id


def usar_camara(monkeypatch, camara) -> CameraSessionManager:
    monkeypatch.setattr(csm_module, "open_camera", lambda _camera_id: camara)
    test_manager = CameraSessionManager()
    monkeypatch.setattr(similarity_router, "camera_session_manager", test_manager)
    return test_manager


def conectar(ws: FakeWebSocket, **params) -> asyncio.Task:
    options = {
        "camera_id": "0",
        "program_id": None,
        "infer_every_n_frames": 1,
        "inference_timeout_s": 2.0,
        "presence_percent": 50.0,
        "roi": None,
        "x1": None,
        "y1": None,
        "x2": None,
        "y2": None,
    }
    options.update(params)
    return asyncio.create_task(similarity_router.similarity_stream(ws, **options))


def similitudes(ws: FakeWebSocket) -> list[dict]:
    return [meta["similarity"] for meta, _ in ws.frames if "similarity" in meta]


async def cerrar(ws: FakeWebSocket, task: asyncio.Task, test_manager: CameraSessionManager) -> None:
    ws.client_disconnect()
    await asyncio.wait_for(task, 5)
    await test_manager.shutdown()


async def test_sin_programa_activo_rechaza_sin_abrir_la_camara(monkeypatch):
    camara = LineaDeProduccion(producto())
    test_manager = usar_camara(monkeypatch, camara)
    ws = FakeWebSocket()
    await asyncio.wait_for(conectar(ws), 5)
    rechazo = ws.json_messages[0]
    assert rechazo["connected"] is False
    assert rechazo["error"] == "NO_ACTIVE_PROGRAM"
    assert rechazo["recoverable"] is False
    assert ws.closed_code == 1008
    assert camara.reads == 0
    await test_manager.shutdown()


async def test_programa_inexistente_responde_program_not_found(monkeypatch):
    test_manager = usar_camara(monkeypatch, LineaDeProduccion(producto()))
    ws = FakeWebSocket()
    await asyncio.wait_for(conectar(ws, program_id="no-existe"), 5)
    assert ws.json_messages[0]["error"] == "PROGRAM_NOT_FOUND"
    await test_manager.shutdown()


async def test_cada_frame_inferido_trae_la_similitud_del_programa_activo(monkeypatch):
    program_id = crear_programa()
    test_manager = usar_camara(monkeypatch, LineaDeProduccion(producto(), con_producto=1000))
    ws = FakeWebSocket()
    task = conectar(ws)
    await wait_until(lambda: len(similitudes(ws)) >= 3)
    actual = similitudes(ws)[-1]
    assert actual["program_id"] == program_id
    assert actual["program_name"] == "Galletas"
    assert actual["similarity_percent"] == 100.0
    assert actual["passed"] is True
    assert actual["threshold_percent"] == 80.0
    assert actual["calibrated"] is True
    assert actual["present"] is True
    await cerrar(ws, task, test_manager)


async def test_un_producto_bueno_que_pasa_queda_como_ultimo_producto_ok(monkeypatch):
    crear_programa()
    test_manager = usar_camara(monkeypatch, LineaDeProduccion(producto()))
    ws = FakeWebSocket()
    task = conectar(ws)
    await wait_until(lambda: any(s["last_product"] for s in similitudes(ws)))
    ultimo = next(s for s in similitudes(ws) if s["last_product"])["last_product"]
    assert ultimo["index"] == 1
    assert ultimo["passed"] is True
    assert ultimo["similarity_percent"] >= 80
    await cerrar(ws, task, test_manager)


async def test_un_producto_incompleto_que_pasa_queda_como_no_cumple(monkeypatch):
    crear_programa()
    test_manager = usar_camara(monkeypatch, LineaDeProduccion(producto(faltante=True)))
    ws = FakeWebSocket()
    # La pieza incompleta da ~22 % y la banda vacía 0 %: con presencia en 10 %
    # la pieza cuenta como producto que pasa y la banda vacía no.
    task = conectar(ws, presence_percent=10.0)
    await wait_until(lambda: any(s["last_product"] for s in similitudes(ws)), timeout=8)
    ultimo = next(s for s in similitudes(ws) if s["last_product"])["last_product"]
    assert ultimo["passed"] is False
    assert ultimo["similarity_percent"] < 80
    await cerrar(ws, task, test_manager)


async def test_compara_solo_la_zona_de_la_roi(monkeypatch):
    # Flujo de la pantalla principal: la foto modelo es el producto solo, y en el
    # video el producto ocupa la zona de la ROI dentro de una escena más grande.
    zona = producto()
    with session_scope() as session:
        program = programs.create_program(
            session,
            name="Producto en la ROI",
            reference=UploadedImage(png(zona), "image/png"),
            good_samples=[UploadedImage(png(producto(desplazamiento=d)), "image/png") for d in (-1, 0, 1)],
        )
        programs.activate_program(session, program.id)
    escena = np.full((240, 320, 3), 255, np.uint8)  # alrededor, algo muy distinto
    escena[60:180, 80:240] = zona                 # el producto, en x 80–240, y 60–180

    test_manager = usar_camara(monkeypatch, LineaDeProduccion(escena, con_producto=1000))
    ws = FakeWebSocket()
    task = conectar(ws, x1=80, y1=60, x2=240, y2=180)
    await wait_until(lambda: len(similitudes(ws)) >= 2)
    con_roi = similitudes(ws)[-1]
    assert con_roi["roi"] == [80, 60, 240, 180]
    assert con_roi["similarity_percent"] == 100.0
    await cerrar(ws, task, test_manager)

    test_manager = usar_camara(monkeypatch, LineaDeProduccion(escena, con_producto=1000))
    ws = FakeWebSocket()
    task = conectar(ws)
    await wait_until(lambda: len(similitudes(ws)) >= 2)
    sin_roi = similitudes(ws)[-1]
    assert sin_roi["roi"] is None
    assert sin_roi["similarity_percent"] < con_roi["similarity_percent"]
    await cerrar(ws, task, test_manager)


async def test_la_roi_se_puede_cambiar_en_vivo(monkeypatch):
    crear_programa()
    test_manager = usar_camara(monkeypatch, LineaDeProduccion(producto(), con_producto=1000))
    ws = FakeWebSocket()
    task = conectar(ws)
    await wait_until(lambda: len(similitudes(ws)) >= 2)
    ws.client_send({"type": "update_roi", "roi": {"x1": 10, "y1": 10, "x2": 100, "y2": 100}})
    await wait_until(lambda: any(s["roi"] == [10, 10, 100, 100] for s in similitudes(ws)))
    await cerrar(ws, task, test_manager)


async def test_usa_un_programa_concreto_aunque_no_sea_el_activo(monkeypatch):
    crear_programa(nombre="Activo")
    otro = crear_programa(activo=False, nombre="Otro")
    test_manager = usar_camara(monkeypatch, LineaDeProduccion(producto(), con_producto=1000))
    ws = FakeWebSocket()
    task = conectar(ws, program_id=otro)
    await wait_until(lambda: len(similitudes(ws)) >= 1)
    assert similitudes(ws)[-1]["program_name"] == "Otro"
    await cerrar(ws, task, test_manager)


async def test_desconectar_libera_la_camara(monkeypatch):
    crear_programa()
    camara = LineaDeProduccion(producto(), con_producto=1000)
    test_manager = usar_camara(monkeypatch, camara)
    ws = FakeWebSocket()
    task = conectar(ws)
    await wait_until(lambda: len(similitudes(ws)) >= 1)
    ws.client_disconnect()
    await asyncio.wait_for(task, 5)
    assert test_manager.is_busy is False
    assert camara.released == 1
    await test_manager.shutdown()
