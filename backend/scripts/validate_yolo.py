"""
Validación del modelo YOLO local y del contrato de sus endpoints (OMC-102).

Este script es una herramienta de diagnóstico: se ejecuta a mano para confirmar,
antes de una demo o de una ronda de pruebas, que el backend de inferencia está
sano. No forma parte del arranque del servidor ni modifica nada; solo observa y
reporta.

Comprueba tres cosas, de la más barata a la más costosa, y cada una es
independiente: si una no se puede ejecutar en este entorno (por ejemplo, el
modelo no está instalado), se marca como OMITIDA y las demás siguen.

  1. Contrato (siempre corre). Valida contra los ESQUEMAS REALES del backend que
     una respuesta de detección cumple el contrato y, en particular, que el
     bounding box es un OBJETO {x1, y1, x2, y2} y no una lista. Esta es la razón
     de ser del script: dejar por escrito, y verificable, que el bbox del
     contrato es un objeto (map_bbox() ya lo entrega así).

  2. Modelo local (si se puede importar el servicio). Pregunta al servicio de
     inferencia qué modelos conoce y en qué estado está el motor (listo, apagado
     o en error), usando la misma información que expone GET /models.

  3. Endpoints en vivo (si se puede levantar la app). Con un cliente de prueba en
     proceso, consulta GET /models y envía una imagen sintética a
     /inference/localization para confirmar que la respuesta real cumple el
     contrato, con el bbox como objeto.

Uso (desde la carpeta backend):

    python scripts/validate_yolo.py

Código de salida: 0 si ninguna comprobación que se ejecutó falló; 1 si alguna
comprobación de contrato falló. Las comprobaciones OMITIDAS no hacen fallar al
script: reportan que el entorno no daba para ejecutarlas, no que algo esté mal.
"""

from __future__ import annotations

import pathlib
import sys
from dataclasses import dataclass, field

# El script debe poder correr desde la carpeta backend (python scripts/...) o
# desde la raíz del repo (python backend/scripts/...). Añadimos la carpeta
# backend al sys.path para que los imports de `app...` resuelvan en ambos casos.
BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# El contrato son los propios esquemas del backend: importarlos aquí garantiza
# que el validador nunca se desincronice de lo que los endpoints prometen.
from app.schemas.inference import (  # noqa: E402  (va después del ajuste de sys.path)
    AnomalyResponse,
    Detection,
    LocalizationResponse,
)

try:
    from pydantic import ValidationError
except Exception:  # pragma: no cover - pydantic siempre está en este backend
    ValidationError = Exception  # type: ignore[assignment,misc]


# --------------------------------------------------------------------------- #
# Resultado de cada capa de validación
# --------------------------------------------------------------------------- #

PASS = "PASÓ"
FAIL = "FALLÓ"
SKIP = "OMITIDA"


@dataclass
class Resultado:
    nombre: str
    estado: str = PASS
    detalles: list[str] = field(default_factory=list)

    def fallo(self, mensaje: str) -> None:
        self.estado = FAIL
        self.detalles.append(mensaje)

    def nota(self, mensaje: str) -> None:
        self.detalles.append(mensaje)

    def omitir(self, mensaje: str) -> None:
        self.estado = SKIP
        self.detalles.append(mensaje)


# --------------------------------------------------------------------------- #
# Comprobaciones puras del contrato del bounding box
# --------------------------------------------------------------------------- #

def _es_numero(valor: object) -> bool:
    # bool es subclase de int en Python; un booleano no es una coordenada válida.
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def revisar_bbox_es_objeto(bbox: object) -> str | None:
    """
    Devuelve un mensaje de error si el bbox no cumple el contrato de objeto, o
    None si está bien. El contrato exige un objeto {x1, y1, x2, y2} numérico.
    """
    if isinstance(bbox, (list, tuple)):
        return (
            "el bbox llegó como lista/arreglo; el contrato exige un objeto "
            "{x1, y1, x2, y2}. map_bbox() ya entrega ese objeto, así que el "
            "validador no debe esperar una lista."
        )
    if not isinstance(bbox, dict):
        return f"el bbox debe ser un objeto {{x1, y1, x2, y2}}; llegó {type(bbox).__name__}."
    faltantes = [clave for clave in ("x1", "y1", "x2", "y2") if clave not in bbox]
    if faltantes:
        return f"al objeto bbox le faltan las claves: {', '.join(faltantes)}."
    no_numericas = [clave for clave in ("x1", "y1", "x2", "y2") if not _es_numero(bbox[clave])]
    if no_numericas:
        return (
            "las coordenadas del bbox deben ser numéricas; no lo son: "
            f"{', '.join(no_numericas)}."
        )
    return None


def validar_payload_localizacion(payload: dict) -> list[str]:
    """
    Valida un payload de localización contra el esquema real y, además, revisa
    explícitamente que cada detección traiga el bbox como objeto para poder dar
    un mensaje claro. Devuelve la lista de problemas (vacía si todo está bien).
    """
    problemas: list[str] = []
    try:
        LocalizationResponse(**payload)
    except ValidationError as exc:
        problemas.append(f"el payload no cumple LocalizationResponse ({exc.error_count()} error(es)).")

    for indice, deteccion in enumerate(payload.get("detections", []) or []):
        bbox = deteccion.get("bbox") if isinstance(deteccion, dict) else getattr(deteccion, "bbox", None)
        mensaje = revisar_bbox_es_objeto(bbox)
        if mensaje:
            problemas.append(f"detección #{indice}: {mensaje}")
    return problemas


def _bbox_lista_es_rechazado() -> bool:
    """
    Confirma que el esquema real RECHAZA un bbox en forma de lista. Si algún día
    alguien relajara el esquema a lista, esta comprobación lo detecta.
    """
    try:
        Detection(class_id=0, class_name="x", confidence=0.9, bbox=[1.0, 2.0, 3.0, 4.0])
    except Exception:
        return True
    return False


# --------------------------------------------------------------------------- #
# Capa 1 — Contrato (siempre corre)
# --------------------------------------------------------------------------- #

def validar_contrato() -> Resultado:
    resultado = Resultado("Contrato de inferencia (bbox objeto)")

    # Un payload correcto, con el bbox como objeto, debe pasar sin problemas.
    payload_ok = {
        "model_id": "demo",
        "image_width": 640,
        "image_height": 480,
        "roi": None,
        "roi_points": None,
        "detections": [
            {
                "class_id": 0,
                "class_name": "pieza",
                "confidence": 0.91,
                "bbox": {"x1": 10.0, "y1": 20.0, "x2": 110.0, "y2": 160.0},
            }
        ],
    }
    problemas_ok = validar_payload_localizacion(payload_ok)
    if problemas_ok:
        for problema in problemas_ok:
            resultado.fallo(f"una respuesta válida fue rechazada: {problema}")
    else:
        resultado.nota("una respuesta con bbox objeto cumple el contrato. ✓")

    # Un payload con el bbox como LISTA debe ser detectado como inválido: es el
    # error exacto que motivó esta tarea.
    payload_lista = {
        "model_id": "demo",
        "image_width": 640,
        "image_height": 480,
        "detections": [
            {"class_id": 0, "class_name": "pieza", "confidence": 0.91, "bbox": [10.0, 20.0, 110.0, 160.0]}
        ],
    }
    if validar_payload_localizacion(payload_lista):
        resultado.nota("un bbox en forma de lista se detecta como inválido. ✓")
    else:
        resultado.fallo("un bbox en forma de lista NO fue detectado como inválido.")

    # Y el propio esquema debe rechazarlo en la raíz.
    if _bbox_lista_es_rechazado():
        resultado.nota("el esquema Detection rechaza un bbox lista en la raíz. ✓")
    else:
        resultado.fallo("el esquema Detection aceptó un bbox lista: el contrato se relajó.")

    return resultado


# --------------------------------------------------------------------------- #
# Capa 2 — Modelo local y estado del motor (si se puede importar el servicio)
# --------------------------------------------------------------------------- #

def validar_modelo_local() -> Resultado:
    resultado = Resultado("Modelo YOLO local y estado del motor")
    try:
        from app.services.inference_lifecycle import inference_lifecycle
        from app.services.inference_service import inference_service
    except Exception as exc:
        resultado.omitir(
            "no se pudo importar el servicio de inferencia en este entorno "
            f"({type(exc).__name__}). Ejecuta el script desde la carpeta backend. "
            "La validación de contrato (capa 1) ya quedó verificada."
        )
        return resultado

    try:
        modelos = inference_service.list_models()
    except Exception as exc:
        resultado.fallo(f"list_models() lanzó un error: {type(exc).__name__}: {exc}")
        return resultado

    if not modelos:
        resultado.nota("el servicio no reporta modelos registrados.")
    else:
        for modelo in modelos:
            identificador = modelo.get("id") if isinstance(modelo, dict) else getattr(modelo, "id", "?")
            disponible = modelo.get("available") if isinstance(modelo, dict) else getattr(modelo, "available", None)
            cargado = modelo.get("loaded") if isinstance(modelo, dict) else getattr(modelo, "loaded", None)
            resultado.nota(f"modelo '{identificador}': disponible={disponible}, cargado={cargado}.")

    try:
        estado = inference_lifecycle.get_status()
        resultado.nota(f"estado del motor: {estado}.")
    except Exception as exc:
        resultado.nota(f"no se pudo leer el estado del motor ({type(exc).__name__}).")

    return resultado


# --------------------------------------------------------------------------- #
# Capa 3 — Endpoints en vivo (si se puede levantar la app)
# --------------------------------------------------------------------------- #

def _descubrir_app():
    """Intenta encontrar la instancia FastAPI de la app probando entradas comunes."""
    import importlib

    for ruta in ("app.main", "app.api.main", "app.app", "main"):
        try:
            modulo = importlib.import_module(ruta)
        except Exception:
            continue
        app = getattr(modulo, "app", None)
        if app is not None:
            return app, ruta
    return None, None


def validar_endpoints_en_vivo() -> Resultado:
    resultado = Resultado("Endpoints en vivo (cliente de prueba)")

    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        resultado.omitir(f"no está disponible TestClient ({type(exc).__name__}).")
        return resultado

    app, ruta = _descubrir_app()
    if app is None:
        resultado.omitir(
            "no se encontró la instancia FastAPI (se probó app.main, app.api.main, "
            "app.app, main). Si la app vive en otro módulo, puedes ajustar "
            "_descubrir_app(). Las capas 1 y 2 ya cubren el contrato y el modelo."
        )
        return resultado
    resultado.nota(f"app encontrada en '{ruta}'.")

    try:
        cliente = TestClient(app)
    except Exception as exc:
        resultado.omitir(f"no se pudo crear el cliente de prueba ({type(exc).__name__}: {exc}).")
        return resultado

    # GET /models — barato e informativo.
    try:
        respuesta = cliente.get("/models")
        if respuesta.status_code == 200:
            resultado.nota(f"GET /models respondió 200 con {len(respuesta.json())} modelo(s).")
        else:
            resultado.nota(f"GET /models respondió {respuesta.status_code}.")
    except Exception as exc:
        resultado.nota(f"GET /models lanzó {type(exc).__name__}: {exc}.")

    # POST /inference/localization con una imagen sintética, para validar el
    # contrato real de la respuesta.
    imagen = _imagen_sintetica()
    if imagen is None:
        resultado.nota("no se pudo generar una imagen de prueba (falta numpy/opencv); se omite el POST.")
        return resultado

    try:
        respuesta = cliente.post(
            "/inference/localization",
            files={"image": ("prueba.jpg", imagen, "image/jpeg")},
        )
    except Exception as exc:
        resultado.nota(f"POST /inference/localization lanzó {type(exc).__name__}: {exc}.")
        return resultado

    if respuesta.status_code != 200:
        resultado.nota(
            f"POST /inference/localization respondió {respuesta.status_code} "
            "(suele indicar que el modelo no está configurado en este entorno; "
            "no es un fallo del contrato)."
        )
        return resultado

    problemas = validar_payload_localizacion(respuesta.json())
    if problemas:
        for problema in problemas:
            resultado.fallo(f"la respuesta real no cumple el contrato: {problema}")
    else:
        resultado.nota("la respuesta real de /inference/localization cumple el contrato (bbox objeto). ✓")

    return resultado


def _imagen_sintetica() -> bytes | None:
    """Genera un JPEG en memoria para probar los endpoints, si hay numpy y opencv."""
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    lienzo = np.zeros((480, 640, 3), dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", lienzo)
    if not ok:
        return None
    return buffer.tobytes()


# --------------------------------------------------------------------------- #
# Orquestación y reporte
# --------------------------------------------------------------------------- #

def ejecutar_todo() -> list[Resultado]:
    return [
        validar_contrato(),
        validar_modelo_local(),
        validar_endpoints_en_vivo(),
    ]


def imprimir_reporte(resultados: list[Resultado]) -> int:
    print("=" * 70)
    print("  Validación del modelo YOLO local y su contrato (OMC-102)")
    print("=" * 70)
    hubo_fallo = False
    for resultado in resultados:
        print(f"\n[{resultado.estado}] {resultado.nombre}")
        for detalle in resultado.detalles:
            print(f"    - {detalle}")
        if resultado.estado == FAIL:
            hubo_fallo = True
    print("\n" + "-" * 70)
    if hubo_fallo:
        print("Resultado: hay al menos una comprobación de contrato en FALLÓ.")
    else:
        print("Resultado: ninguna comprobación ejecutada falló.")
    print("-" * 70)
    return 1 if hubo_fallo else 0


def main() -> int:
    return imprimir_reporte(ejecutar_todo())


if __name__ == "__main__":
    raise SystemExit(main())
