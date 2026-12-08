"""
Demostración de la similitud contra un producto modelo (golden sample).

Usa el mismo servicio que POST /inference/similarity, sin levantar el servidor.

Con tus fotos:
    cd backend
    python scripts/demo_similitud.py --modelo modelo.jpg --buenas carpeta_buenas fotos/*.jpg

    --modelo   foto del producto impecable
    --buenas   (opcional) carpeta con fotos de producto bueno para calibrar
    --umbral   (opcional) % para aprobar, 80 por defecto
    resto      fotos a inspeccionar

Sin fotos (bandejas de galletas sintéticas):
    python scripts/demo_similitud.py --sinteticas
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.similarity_service import DEFAULT_THRESHOLD_PERCENT, SimilarityService  # noqa: E402

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def load(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise SystemExit(f"No se pudo leer la imagen: {path}")
    return image


def images_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)


# ── Bandejas sintéticas ───────────────────────────────────────────────────────

_rng = np.random.default_rng(7)


def bandeja(faltantes=(), rotas=(), quemadas=(), dx=0, dy=0, brillo=0) -> np.ndarray:
    """Bandeja transparente con 12 galletas sobre una banda gris."""
    img = np.full((480, 640, 3), (205, 210, 215), np.uint8)
    cv2.rectangle(img, (110 + dx, 90 + dy), (530 + dx, 390 + dy), (235, 240, 242), -1)
    cv2.rectangle(img, (110 + dx, 90 + dy), (530 + dx, 390 + dy), (180, 185, 190), 3)
    for k in range(12):
        fila, col = divmod(k, 4)
        c = (165 + col * 100 + dx + int(_rng.integers(-3, 4)), 140 + fila * 100 + dy + int(_rng.integers(-3, 4)))
        if k in faltantes:
            continue
        color = (40, 90, 140) if k in quemadas else (95, 160, 210)
        cv2.circle(img, c, 38 + int(_rng.integers(-2, 3)), color, -1)
        for _ in range(5):
            p = (c[0] + int(_rng.integers(-22, 23)), c[1] + int(_rng.integers(-22, 23)))
            cv2.circle(img, p, 4, (30, 50, 70), -1)
        if k in rotas:
            cv2.rectangle(img, (c[0], c[1] - 40), (c[0] + 42, c[1]), (235, 240, 242), -1)
    img = cv2.convertScaleAbs(img, alpha=1.0, beta=brillo)
    noise = _rng.normal(0, 4, img.shape)
    return np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)


def synthetic_cases():
    reference = bandeja()
    goods = [
        bandeja(dx=int(_rng.integers(-15, 16)), dy=int(_rng.integers(-15, 16)), brillo=int(_rng.integers(-15, 16)))
        for _ in range(10)
    ]
    cases = {
        "buena (otra pieza)": bandeja(dx=4, dy=-3),
        "buena, corrida 12 px": bandeja(dx=12, dy=8),
        "buena, más oscura": bandeja(brillo=-15),
        "1 galleta faltante": bandeja(faltantes=(5,)),
        "3 galletas faltantes": bandeja(faltantes=(1, 5, 10)),
        "6 galletas faltantes": bandeja(faltantes=(0, 2, 5, 7, 9, 11)),
        "2 galletas rotas": bandeja(rotas=(2, 7)),
        "2 galletas quemadas": bandeja(quemadas=(3, 8)),
        "bandeja vacía": bandeja(faltantes=tuple(range(12))),
    }
    return reference, goods, cases


# ── Salida ────────────────────────────────────────────────────────────────────

def report(service, reference, goods, cases, threshold) -> None:
    for title, calibration in (("Sin calibrar", []), (f"Calibrado con {len(goods)} fotos buenas", goods)):
        if title.startswith("Calibrado") and not goods:
            continue
        print(f"\n{title} (umbral {threshold:.0f} %)")
        print(f"  {'imagen':28s} {'similitud':>9s}  resultado")
        for name, image in cases.items():
            result = service.compare(image, reference, calibration, threshold)
            verdict = "OK" if result.passed else "NO CUMPLE"
            print(f"  {name:28s} {result.similarity_percent:8.1f} %  {verdict}")
        print(f"  calibración: {result.calibration.to_dict()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modelo", type=Path, help="Foto del producto impecable")
    parser.add_argument("--buenas", type=Path, help="Carpeta con fotos de producto bueno")
    parser.add_argument("--umbral", type=float, default=DEFAULT_THRESHOLD_PERCENT)
    parser.add_argument("--sinteticas", action="store_true", help="Usar bandejas de galletas sintéticas")
    parser.add_argument("fotos", nargs="*", type=Path, help="Fotos a inspeccionar")
    args = parser.parse_args()

    if args.sinteticas:
        reference, goods, cases = synthetic_cases()
    else:
        if not args.modelo or not args.fotos:
            parser.error("indica --modelo y al menos una foto, o usa --sinteticas")
        reference = load(args.modelo)
        goods = [load(p) for p in images_in(args.buenas)] if args.buenas else []
        cases = {p.name: load(p) for p in args.fotos}

    service = SimilarityService()
    start = time.time()
    service.embed(reference)
    print(f"Modelo cargado en {time.time() - start:.1f} s")
    report(service, reference, goods, cases, args.umbral)


if __name__ == "__main__":
    main()
