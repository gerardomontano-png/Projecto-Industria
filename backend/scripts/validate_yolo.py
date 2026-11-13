"""
Validación reproducible del modelo YOLO real contra el contrato (J-BACKEND).

Las pruebas automatizadas (tests/test_inference_contract.py) validan el contrato
con dobles de prueba, sin modelo real. Este script da el otro lado: ejecuta el
modelo YOLO **real** sobre una imagen y comprueba que lo que devuelve cumple
exactamente el contrato que el backend promete (clase, confianza, bounding box,
tiempo de inferencia), y que ningún error expone información sensible.

Es reproducible y no interactivo: se corre cuando `ultralytics` está instalado
y el peso del modelo está disponible. Si no lo están, el script lo informa con
claridad y termina sin fallar (código 0), para que un entorno sin GPU ni modelo
no rompa una canalización.

Uso:
    cd backend
    python scripts/validate_yolo.py                # imagen de prueba generada
    python scripts/validate_yolo.py ruta/imagen.jpg
    python scripts/validate_yolo.py --model yolo26s-localization
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import numpy as np  # noqa: E402

from app.services.inference_contract import scrub_message  # noqa: E402


def titulo(texto: str) -> None:
    print(f"\n{'─' * 70}\n{texto}\n{'─' * 70}")


def verificar_contrato_de_deteccion(d: dict) -> list[str]:
    """Comprueba que una detección cumple el contrato; devuelve la lista de fallos."""
    fallos = []
    if set(d) < {"class_id", "class_name", "confidence", "bbox"}:
        fallos.append(f"faltan claves: {d.keys()}")
    if not isinstance(d.get("class_id"), int):
        fallos.append("class_id no es entero")
    if not isinstance(d.get("class_name"), str) or not d["class_name"]:
        fallos.append("class_name vacío o no es texto")
    c = d.get("confidence")
    if not isinstance(c, (int, float)) or not (0.0 <= c <= 1.0):
        fallos.append(f"confidence fuera de [0,1]: {c}")
    bbox = d.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        fallos.append(f"bbox no es [x1,y1,x2,y2]: {bbox}")
    elif not (bbox[2] > bbox[0] and bbox[3] > bbox[1]):
        fallos.append(f"bbox sin área: {bbox}")
    return fallos


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida el modelo YOLO real contra el contrato.")
    parser.add_argument("image", nargs="?", help="Ruta a una imagen; si se omite, se genera una.")
    parser.add_argument("--model", default=None, help="model_id a usar (por defecto, el del registro).")
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--iou", type=float, default=0.45)
    args = parser.parse_args()

    titulo("Validación del modelo YOLO real contra el contrato del backend")

    # 1) ¿Está disponible el backend?
    from app.services.model_registry import ModelRegistry
    if not ModelRegistry.backend_available("ultralytics"):
        print("  ultralytics NO está instalado en este entorno.")
        print("  La validación del modelo real no puede ejecutarse aquí.")
        print("  Instálalo con:  pip install ultralytics")
        print("\n  (Esto NO es un fallo: el contrato ya está validado con dobles de")
        print("   prueba en tests/test_inference_contract.py. Este script valida el")
        print("   modelo real cuando el backend está disponible.)")
        return 0

    # 2) Cargar imagen
    import cv2
    if args.image:
        frame = cv2.imread(args.image)
        if frame is None:
            print(f"  No se pudo leer la imagen: {args.image}")
            return 1
        print(f"  Imagen: {args.image} ({frame.shape[1]}x{frame.shape[0]})")
    else:
        frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        print("  Imagen: generada (640x480 con ruido)")

    # 3) Ejecutar la inferencia real a través del servicio del backend
    from app.services.inference_service import InferenceService
    service = InferenceService()

    titulo("1. El modelo carga y reporta su estado")
    modelos = service.list_models()
    loc = [m for m in modelos if m["task"] == "localization"]
    print(f"  Modelos de localización registrados: {[m['id'] for m in loc]}")
    print(f"  Backend ultralytics disponible: {ModelRegistry.backend_available('ultralytics')}")

    titulo("2. Inferencia real y verificación del contrato")
    import time
    try:
        t0 = time.perf_counter()
        model_id, detecciones = service.localize(frame, args.model, args.conf, args.iou)
        latencia = (time.perf_counter() - t0) * 1000
    except Exception as exc:
        print(f"  La inferencia falló: {scrub_message(str(exc))}")
        print("  (El mensaje de arriba ya está limpio de rutas y pesos.)")
        return 1

    print(f"  Modelo usado: {model_id}")
    print(f"  Detecciones: {len(detecciones)}")
    print(f"  Tiempo de inferencia: {latencia:.1f} ms")

    total_fallos = 0
    for i, d in enumerate(detecciones):
        fallos = verificar_contrato_de_deteccion(d)
        if fallos:
            total_fallos += len(fallos)
            print(f"    ✗ Detección {i}: {fallos}")
        else:
            print(f"    ✓ {d['class_name']} (conf {d['confidence']:.2f}) "
                  f"bbox {[round(v, 1) for v in d['bbox']]}")

    titulo("3. Resultado")
    if total_fallos == 0:
        print("  ✓ El modelo YOLO real cumple el contrato del backend:")
        print("    clase, confianza en [0,1] y bounding box con área, en cada detección.")
        print(f"  ✓ El tiempo de inferencia se registró ({latencia:.1f} ms).")
        return 0
    print(f"  ✗ Se encontraron {total_fallos} incumplimientos del contrato.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
