"""
Pruebas de los programas de inspección por producto modelo.

Cada prueba usa una base SQLite temporal con las tablas del modelo, y el
servicio de similitud se reemplaza por uno con extractor determinista (sin red
ni pesos), igual que en tests/test_similarity.py.

Ejecutar:
    cd backend
    python -m pytest tests/test_inspection_programs.py -v
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.core.config import Settings
from app.db import InspectionProgram
from app.db.base import Base
from app.db.config import get_database_settings
from app.db.session import dispose_engine, init_engine, session_scope
from app.services import similarity_service as similarity_module
from app.services.similarity_service import MAX_GOOD_SAMPLES, SimilarityService

LIMIT = 300_000  # bytes por imagen en estas pruebas


# ── Dobles y datos ────────────────────────────────────────────────────────────

class FakeExtractor:
    """Vector = imagen en gris reducida a 8×8, desplazada para que sea positiva."""

    def embed(self, image_bgr: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
        return small.astype(np.float32).ravel() + 1.0


def producto(faltante: bool = False, desplazamiento: int = 0, width: int = 160, height: int = 120) -> np.ndarray:
    img = np.full((height, width, 3), 40, np.uint8)
    for i in range(4):
        if faltante and i == 2:
            continue
        cv2.circle(img, (25 + i * 37 + desplazamiento, height // 2), 14, (200, 200, 200), -1)
    return img


def png(img: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return encoded.tobytes()


def buenos(n: int = 3) -> list[np.ndarray]:
    return [producto(desplazamiento=d) for d in range(-(n // 2), n - n // 2)]


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_URL", f"sqlite+pysqlite:///{tmp_path / 'programas.db'}")
    get_database_settings.cache_clear()
    Base.metadata.create_all(init_engine(force=True))
    yield
    dispose_engine()
    get_database_settings.cache_clear()


@pytest.fixture(autouse=True)
def fake_similarity(monkeypatch) -> SimilarityService:
    service = SimilarityService(extractor_factory=FakeExtractor, model_id="fake-v1")
    monkeypatch.setattr(similarity_module, "similarity_service", service)
    return service


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setattr(main_module, "get_settings", lambda: Settings(max_upload_bytes=LIMIT))
    return TestClient(main_module.create_app())


def crear(client, name="Galletas 12 pz", reference=None, goods=(), **form):
    files = [("reference_image", ("modelo.png", png(reference if reference is not None else producto()), "image/png"))]
    files += [("good_samples", (f"bueno{i}.png", png(g), "image/png")) for i, g in enumerate(goods)]
    return client.post("/inspection-programs", data={"name": name, **form}, files=files)


def inspeccionar(client, program_id, image):
    return client.post(
        f"/inspection-programs/{program_id}/inspect",
        files={"image": ("pieza.png", png(image), "image/png")},
    )


# ── Crear y consultar ─────────────────────────────────────────────────────────

def test_crear_programa_guarda_fotos_y_calibracion(client):
    response = crear(client, goods=buenos(3), camera_id="1", threshold_percent="85")
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Galletas 12 pz"
    assert body["camera_id"] == "1"
    assert body["threshold_percent"] == 85.0
    assert body["method"] == "similarity"
    assert body["is_active"] is False
    assert body["model_id"] == "fake-v1"
    assert body["calibration"]["calibrated"] is True
    assert body["calibration"]["samples"] == 3
    kinds = [i["kind"] for i in body["images"]]
    assert kinds.count("reference") == 1 and kinds.count("good") == 3


def test_sin_fotos_buenas_el_programa_queda_sin_calibrar(client):
    body = crear(client).json()
    assert body["calibration"] == {"calibrated": False, "samples": 0, "good_mean": 1.0, "floor": 0.5}


def test_listar_y_ver_programas(client):
    a = crear(client, name="B línea").json()
    crear(client, name="A línea")
    listado = client.get("/inspection-programs").json()
    assert [p["name"] for p in listado] == ["A línea", "B línea"]
    assert client.get(f"/inspection-programs/{a['id']}").json()["name"] == "B línea"


def test_descargar_la_foto_del_producto_modelo(client):
    body = crear(client).json()
    url = next(i["url"] for i in body["images"] if i["kind"] == "reference")
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content == png(producto())


def test_programa_inexistente_responde_404(client):
    response = client.get("/inspection-programs/no-existe")
    assert response.status_code == 404
    assert response.json()["detail"]["error"] == "PROGRAM_NOT_FOUND"


# ── Validaciones ──────────────────────────────────────────────────────────────

def test_nombre_repetido_responde_409(client):
    crear(client)
    response = crear(client)
    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "PROGRAM_NAME_TAKEN"


def test_nombre_vacio_responde_400(client):
    assert crear(client, name="   ").status_code == 400


def test_foto_invalida_responde_400_y_no_guarda_nada(client):
    files = [("reference_image", ("modelo.png", b"no es imagen", "image/png"))]
    response = client.post("/inspection-programs", data={"name": "X"}, files=files)
    assert response.status_code == 400
    assert client.get("/inspection-programs").json() == []


def test_demasiadas_fotos_buenas_responde_400(client):
    goods = [producto(width=40, height=30)] * (MAX_GOOD_SAMPLES + 1)
    response = crear(client, goods=goods)
    assert response.status_code == 400
    assert str(MAX_GOOD_SAMPLES) in response.json()["detail"]


def test_roi_incompleta_responde_400(client):
    assert crear(client, x1="0", y1="0").status_code == 400


def test_roi_fuera_de_la_imagen_responde_400(client):
    response = crear(client, x1="0", y1="0", x2="999", y2="999")
    assert response.status_code == 400
    assert response.json()["detail"]["field"] == "roi"


def test_umbral_fuera_de_rango_responde_422(client):
    assert crear(client, threshold_percent="150").status_code == 422


def test_respeta_el_limite_de_tamano_de_subida(client):
    files = [("reference_image", ("grande.png", b"\x00" * (LIMIT * 3), "image/png"))]
    assert client.post("/inspection-programs", data={"name": "X"}, files=files).status_code == 413


# ── Programa activo ───────────────────────────────────────────────────────────

def test_sin_programa_activo_responde_404(client):
    response = client.get("/inspection-programs/active")
    assert response.status_code == 404
    assert response.json()["detail"]["error"] == "NO_ACTIVE_PROGRAM"


def test_activar_un_programa_desactiva_el_anterior(client):
    a = crear(client, name="A").json()
    b = crear(client, name="B").json()
    client.post(f"/inspection-programs/{a['id']}/activate")
    client.post(f"/inspection-programs/{b['id']}/activate")
    assert client.get("/inspection-programs/active").json()["id"] == b["id"]
    activos = [p["name"] for p in client.get("/inspection-programs").json() if p["is_active"]]
    assert activos == ["B"]


def test_activar_dos_veces_es_idempotente(client):
    a = crear(client).json()
    client.post(f"/inspection-programs/{a['id']}/activate")
    assert client.post(f"/inspection-programs/{a['id']}/activate").json()["is_active"] is True


def test_desactivar(client):
    a = crear(client).json()
    client.post(f"/inspection-programs/{a['id']}/activate")
    assert client.post(f"/inspection-programs/{a['id']}/deactivate").json()["is_active"] is False
    assert client.get("/inspection-programs/active").status_code == 404


# ── Inspeccionar ──────────────────────────────────────────────────────────────

def test_inspeccionar_usa_la_calibracion_y_el_umbral_del_programa(client):
    program = crear(client, goods=buenos(3)).json()
    bueno = inspeccionar(client, program["id"], producto(desplazamiento=1)).json()
    malo = inspeccionar(client, program["id"], producto(faltante=True)).json()
    assert bueno["passed"] is True
    assert malo["passed"] is False
    assert malo["similarity_percent"] < bueno["similarity_percent"]
    assert bueno["program_id"] == program["id"]
    assert bueno["threshold_percent"] == 80.0
    assert bueno["calibration"]["samples"] == 3


def test_inspeccionar_con_el_programa_activo(client):
    program = crear(client).json()
    imagen = {"image": ("pieza.png", png(producto()), "image/png")}
    assert client.post("/inspection-programs/active/inspect", files=imagen).status_code == 404
    client.post(f"/inspection-programs/{program['id']}/activate")
    response = client.post("/inspection-programs/active/inspect", files=imagen)
    assert response.status_code == 200
    assert response.json()["similarity_percent"] == 100.0


def test_inspeccionar_recorta_con_la_roi_del_programa(client):
    program = crear(client, x1="0", y1="0", x2="90", y2="120").json()
    image = producto()
    image[:, 100:] = 255  # fuera de la ROI cambia; dentro es igual
    body = inspeccionar(client, program["id"], image).json()
    assert body["similarity_percent"] == 100.0
    assert body["roi"] == [0, 0, 90, 120]


def test_inspeccionar_no_vuelve_a_procesar_las_fotos(client, fake_similarity, monkeypatch):
    program = crear(client, goods=buenos(3)).json()
    llamadas = []
    original = fake_similarity.build_profile
    monkeypatch.setattr(fake_similarity, "build_profile", lambda *a, **k: llamadas.append(1) or original(*a, **k))
    inspeccionar(client, program["id"], producto())
    assert llamadas == []


def test_si_cambia_el_modelo_se_reprocesan_las_fotos(client, monkeypatch):
    program = crear(client, goods=buenos(3)).json()
    nuevo = SimilarityService(extractor_factory=FakeExtractor, model_id="fake-v2")
    monkeypatch.setattr(similarity_module, "similarity_service", nuevo)
    assert inspeccionar(client, program["id"], producto()).json()["model_id"] == "fake-v2"
    assert client.get(f"/inspection-programs/{program['id']}").json()["model_id"] == "fake-v2"


# ── Editar, reemplazar fotos y borrar ─────────────────────────────────────────

def test_editar_umbral_y_nombre_no_reprocesa(client, fake_similarity, monkeypatch):
    program = crear(client, goods=buenos(3)).json()
    llamadas = []
    original = fake_similarity.build_profile
    monkeypatch.setattr(fake_similarity, "build_profile", lambda *a, **k: llamadas.append(1) or original(*a, **k))
    response = client.patch(
        f"/inspection-programs/{program['id']}", json={"name": "Nuevo", "threshold_percent": 90}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Nuevo"
    assert response.json()["threshold_percent"] == 90.0
    assert llamadas == []


def test_editar_la_roi_reprocesa_y_quitarla_tambien(client, fake_similarity, monkeypatch):
    program = crear(client).json()
    llamadas = []
    original = fake_similarity.build_profile
    monkeypatch.setattr(fake_similarity, "build_profile", lambda *a, **k: llamadas.append(1) or original(*a, **k))
    con_roi = client.patch(
        f"/inspection-programs/{program['id']}", json={"roi": {"x1": 0, "y1": 0, "x2": 90, "y2": 120}}
    )
    assert con_roi.json()["roi"] == [0, 0, 90, 120]
    sin_roi = client.patch(f"/inspection-programs/{program['id']}", json={"roi": None})
    assert sin_roi.json()["roi"] is None
    assert len(llamadas) == 2


def test_editar_con_nombre_de_otro_programa_responde_409(client):
    crear(client, name="A")
    b = crear(client, name="B").json()
    response = client.patch(f"/inspection-programs/{b['id']}", json={"name": "A"})
    assert response.status_code == 409


def test_reemplazar_fotos_recalibra(client):
    program = crear(client).json()
    files = [("reference_image", ("m.png", png(producto()), "image/png"))]
    files += [("good_samples", (f"b{i}.png", png(g), "image/png")) for i, g in enumerate(buenos(4))]
    response = client.put(f"/inspection-programs/{program['id']}/images", files=files)
    assert response.status_code == 200
    body = response.json()
    assert body["calibration"]["samples"] == 4
    assert len(body["images"]) == 5


def test_borrar_programa_borra_sus_fotos(client):
    program = crear(client, goods=buenos(3)).json()
    assert client.delete(f"/inspection-programs/{program['id']}").status_code == 204
    assert client.get(f"/inspection-programs/{program['id']}").status_code == 404
    with session_scope() as session:
        from app.db.models import InspectionProgramImage

        assert session.query(InspectionProgramImage).count() == 0


# ── Reglas en la base de datos ────────────────────────────────────────────────

def test_la_base_impide_dos_programas_activos():
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        with session_scope() as session:
            session.add_all(
                [
                    InspectionProgram(name="A", is_active=True),
                    InspectionProgram(name="B", is_active=True),
                ]
            )


def test_la_base_impide_una_roi_incompleta():
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        with session_scope() as session:
            session.add(InspectionProgram(name="A", roi_x1=0, roi_y1=0))


# ── Fotos buenas capturadas desde la cámara (PR 3) ────────────────────────────

def agregar_bueno(client, program_id, image):
    return client.post(
        f"/inspection-programs/{program_id}/good-samples",
        files={"image": ("captura.png", png(image), "image/png")},
    )


def test_agregar_foto_buena_recalibra(client):
    program = crear(client).json()
    assert program["calibration"]["samples"] == 0
    for d in (-1, 0, 1):
        response = agregar_bueno(client, program["id"], producto(desplazamiento=d))
        assert response.status_code == 200
    body = response.json()
    assert body["calibration"]["calibrated"] is True
    assert body["calibration"]["samples"] == 3
    posiciones = [i["position"] for i in body["images"] if i["kind"] == "good"]
    assert posiciones == [0, 1, 2]


def test_agregar_foto_buena_respeta_el_maximo(client):
    program = crear(client, goods=[producto(width=40, height=30)] * MAX_GOOD_SAMPLES).json()
    response = agregar_bueno(client, program["id"], producto())
    assert response.status_code == 400


def test_agregar_foto_buena_invalida_responde_400(client):
    program = crear(client).json()
    response = client.post(
        f"/inspection-programs/{program['id']}/good-samples",
        files={"image": ("x.png", b"no es imagen", "image/png")},
    )
    assert response.status_code == 400
    assert client.get(f"/inspection-programs/{program['id']}").json()["calibration"]["samples"] == 0
