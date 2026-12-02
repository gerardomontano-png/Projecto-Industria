"""
Validación del modelo YOLO local y del contrato de sus endpoints (OMC-102).

Herramienta de diagnóstico que se ejecuta a mano, en un entorno COMPLETO (con el
modelo y sus dependencias instalados, p. ej. la Raspberry Pi o un despliegue
real), para confirmar que el backend de inferencia está sano antes de una demo o
una ronda de pruebas. No modifica nada ni forma parte del arranque del servidor.

A diferencia de una versión anterior, este validador es ESTRICTO: si falta la
app, una dependencia o el modelo, o si algún endpoint no responde como debe, el
script FALLA (código de salida 1). No marca esos casos como "omitidos": un
entorno incompleto es precisamente lo que debe detectar.

Qué comprueba:

  1. Contrato (lógica pura). Que el bounding box del contrato sea un OBJETO
     {x1, y1, x2, y2} y no una lista, validado contra los esquemas reales.
  2. App y endpoints en vivo. Levanta la app con un cliente de prueba y exige:
       - GET /models responde 200;
       - POST /inference/localization responde 200, su respuesta cumple el
         contrato (bbox objeto) e incluye `latency_ms`.
     Si la app no se puede importar/crear, si falta una dependencia o si un
     endpoint no responde 200, se reporta como FALLA.

Uso (desde la carpeta backend, en un entorno con el modelo instalado):

    python scripts/validate_yolo.py

Código de salida: 0 si todo pasó; 1 si cualquier comprobación falló.

Nota: en una máquina de desarrollo SIN el modelo ni `ultralytics`, este
validador fallará a propósito (POST /inference/localization responderá 503). Eso
es correcto: indica que el entorno no está listo para inferencia real. Las
pruebas automatizadas de la suite (tests/) sí corren sin el modelo, con dobles.
"""

from __future__ import annotations

import pathlib
import sys

# El script debe poder correr desde backend (python scripts/...) o desde la raíz
# del repo (python backend/scripts/...). Añadimos backend al sys.path para que
# los imports de `app...` resuelvan en ambos casos.
BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# El contrato son los propios esquemas del backend: importarlos aquí garantiza
# que el validador nunca se desincronice de lo que los endpoints prometen.
from app.schemas.inference import (  # noqa: E402  (va después del ajuste de sys.path)
    Detection,
    LocalizationResponse,
)

try:
    from pydantic import ValidationError
except Exception:  # pragma: no cover
    ValidationError = Exception  # type: ignore[assignment,misc]


# --------------------------------------------------------------------------- #
# Comprobaciones puras del contrato del bounding box (las usa test_validate_yolo)
# --------------------------------------------------------------------------- #

def _es_numero(valor: object) -> bool:
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def revisar_bbox_es_objeto(bbox: object) -> str | None:
    """Mensaje de error si el bbox no es un objeto {x1,y1,x2,y2} numérico; None si está bien."""
    if isinstance(bbox, (list, tuple)):
        return (
            "el bbox llegó como lista/arreglo; el contrato exige un objeto "
            "{x1, y1, x2, y2}. map_bbox() ya entrega ese objeto."
        )
    if not isinstance(bbox, dict):
        return f"el bbox debe ser un objeto {{x1, y1, x2, y2}}; llegó {type(bbox).__name__}."
    faltantes = [c for c in ("x1", "y1", "x2", "y2") if c not in bbox]
    if faltantes:
        return f"al objeto bbox le faltan las claves: {', '.join(faltantes)}."
    no_num = [c for c in ("x1", "y1", "x2", "y2") if not _es_numero(bbox[c])]
    if no_num:
        return f"las coordenadas del bbox deben ser numéricas; no lo son: {', '.join(no_num)}."
    return None


def validar_payload_localizacion(payload: dict) -> list[str]:
    """Valida un payload de localización contra el esquema real y el contrato de bbox."""
    problemas: list[str] = []
    try:
        LocalizationResponse(**payload)
    except ValidationError as exc:
        problemas.append(f"el payload no cumple LocalizationResponse ({exc.error_count()} error(es)).")
    for i, det in enumerate(payload.get("detections", []) or []):
        bbox = det.get("bbox") if isinstance(det, dict) else getattr(det, "bbox", None)
        msg = revisar_bbox_es_objeto(bbox)
        if msg:
            problemas.append(f"detección #{i}: {msg}")
    return problemas


def _bbox_lista_es_rechazado() -> bool:
    """Confirma que el esquema real RECHAZA un bbox en forma de lista."""
    try:
        Detection(class_id=0, class_name="x", confidence=0.9, bbox=[1.0, 2.0, 3.0, 4.0])
    except Exception:
        return True
    return False


# --------------------------------------------------------------------------- #
# Capa 1 — Contrato (lógica pura, siempre corre)
# --------------------------------------------------------------------------- #

def validar_contrato() -> list[str]:
    problemas: list[str] = []

    payload_ok = {
        "model_id": "demo",
        "image_width": 640,
        "image_height": 480,
        "latency_ms": 12.3,
        "detections": [
            {
                "class_id": 0,
                "class_name": "pieza",
                "confidence": 0.91,
                "bbox": {"x1": 10.0, "y1": 20.0, "x2": 110.0, "y2": 160.0},
            }
        ],
    }
    for p in validar_payload_localizacion(payload_ok):
        problemas.append(f"una respuesta válida fue rechazada: {p}")

    payload_lista = {
        "model_id": "demo",
        "image_width": 640,
        "image_height": 480,
        "detections": [
            {"class_id": 0, "class_name": "pieza", "confidence": 0.91, "bbox": [10.0, 20.0, 110.0, 160.0]}
        ],
    }
    if not validar_payload_localizacion(payload_lista):
        problemas.append("un bbox en forma de lista NO fue detectado como inválido.")

    if not _bbox_lista_es_rechazado():
        problemas.append("el esquema Detection aceptó un bbox lista: el contrato se relajó.")

    return problemas


# --------------------------------------------------------------------------- #
# Capa 2 — App y endpoints en vivo (ESTRICTA: faltar algo es FALLA, no omisión)
# --------------------------------------------------------------------------- #

def _imagen_sintetica() -> bytes | None:
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    ok, buffer = cv2.imencode(".jpg", np.zeros((480, 640, 3), dtype=np.uint8))
    return buffer.tobytes() if ok else None


def validar_app_y_endpoints() -> list[str]:
    problemas: list[str] = []

    try:
        import app.main as main_module
        from fastapi.testclient import TestClient
    except Exception as exc:
        return [f"no se pudo importar la app o TestClient (¿falta una dependencia?): {exc!r}"]

    try:
        cliente = TestClient(main_module.create_app())
    except Exception as exc:
        return [f"no se pudo crear la app: {exc!r}"]

    try:
        respuesta = cliente.get("/models")
    except Exception as exc:
        return [f"GET /models lanzó una excepción: {exc!r}"]
    if respuesta.status_code != 200:
        problemas.append(f"GET /models respondió {respuesta.status_code}; se esperaba 200.")

    imagen = _imagen_sintetica()
    if imagen is None:
        problemas.append("no se pudo generar la imagen de prueba (falta numpy u opencv).")
        return problemas

    try:
        respuesta = cliente.post(
            "/inference/localization",
            files={"image": ("prueba.jpg", imagen, "image/jpeg")},
        )
    except Exception as exc:
        problemas.append(f"POST /inference/localization lanzó una excepción: {exc!r}")
        return problemas

    if respuesta.status_code != 200:
        problemas.append(
            f"POST /inference/localization respondió {respuesta.status_code}; se esperaba 200. "
            "Suele indicar que el modelo o una dependencia (p. ej. ultralytics) no están "
            "instalados en este entorno."
        )
        return problemas

    data = respuesta.json()
    if "latency_ms" not in data:
        problemas.append("la respuesta de /inference/localization no incluye latency_ms.")
    problemas.extend(validar_payload_localizacion(data))
    return problemas


# --------------------------------------------------------------------------- #
# Orquestación
# --------------------------------------------------------------------------- #

def main() -> int:
    print("=" * 70)
    print("  Validación del modelo YOLO local y su contrato (OMC-102)")
    print("=" * 70)

    secciones = [
        ("Contrato de inferencia (bbox objeto)", validar_contrato()),
        ("App y endpoints en vivo", validar_app_y_endpoints()),
    ]

    hubo_fallo = False
    for nombre, problemas in secciones:
        estado = "FALLÓ" if problemas else "PASÓ"
        print(f"\n[{estado}] {nombre}")
        for p in problemas:
            print(f"    - {p}")
        if problemas:
            hubo_fallo = True

    print("\n" + "-" * 70)
    print("Resultado:", "hubo FALLAS." if hubo_fallo else "todo en orden.")
    print("-" * 70)
    return 1 if hubo_fallo else 0


if __name__ == "__main__":
    raise SystemExit(main())
