"""
Similitud contra un producto modelo ("golden sample").

Responde qué tan parecida es una imagen al producto modelo, como porcentaje, y
si pasa el umbral (80 % por defecto). No localiza defectos: para eso está la
tarea de anomalías.

Cómo funciona
-------------
1. Un modelo preentrenado (EfficientNet-B0 de torchvision, ImageNet) convierte
   cada imagen en un vector de características ("embedding") de 1280 valores.
2. La similitud cruda es el coseno entre el vector de la imagen y el del
   producto modelo: 1.0 = idénticas para el modelo.
3. El coseno crudo NO es un porcentaje calibrado: dos objetos distintos pueden
   dar 0.6–0.8. Por eso se traduce a % con una escala:

       % = (coseno − piso) / (típico_bueno − piso) × 100, recortado a [0, 100]

   - Sin fotos de calibración: típico_bueno = 1.0 y piso = DEFAULT_FLOOR.
     Es una aproximación; el umbral es menos confiable.
   - Con fotos de producto bueno (calibración): típico_bueno es la similitud
     promedio de los buenos y el piso queda MARGIN_SIGMAS desviaciones por
     debajo. Con 10 desviaciones, el 80 % equivale a "2 desviaciones por debajo
     de un producto bueno típico": un bueno normal rara vez queda por debajo y
     algo claramente distinto sí.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, Sequence

import cv2
import numpy as np

from app.services.inference_service import InferenceError

logger = logging.getLogger(__name__)

MODEL_ID = "efficientnet_b0-imagenet"
INPUT_SIZE = 224
DEFAULT_THRESHOLD_PERCENT = 80.0
DEFAULT_FLOOR = 0.5          # coseno que equivale a 0 % sin calibración
MARGIN_SIGMAS = 10.0         # el piso queda a 10 desviaciones del típico bueno
MIN_MARGIN = 0.05            # margen mínimo, por si los buenos casi no varían
MAX_GOOD_SAMPLES = 20

_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class SimilarityModelError(InferenceError):
    """El modelo de características no se pudo cargar o ejecutar (503)."""


class FeatureExtractor(Protocol):
    """Convierte una imagen BGR en un vector de características."""

    def embed(self, image_bgr: np.ndarray) -> np.ndarray: ...


# ── Extractor real ────────────────────────────────────────────────────────────

class EfficientNetExtractor:
    """
    EfficientNet-B0 preentrenado, sin la capa de clasificación.

    Se carga la primera vez que se usa (los pesos se toman de la caché de torch;
    si no están, torchvision los descarga una vez). Corre en CPU.
    """

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                try:
                    import torch  # noqa: F401  (se importa aquí para no cargarlo al arrancar)
                    from torchvision.models import EfficientNet_B0_Weights, efficientnet_b0

                    model = efficientnet_b0(weights=EfficientNet_B0_Weights.IMAGENET1K_V1)
                    model.classifier = torch.nn.Identity()
                    model.eval()
                    self._model = model
                except Exception as exc:  # pesos ausentes sin red, torch roto, etc.
                    raise SimilarityModelError(
                        f"No se pudo cargar el modelo de similitud: {exc}"
                    ) from exc
        return self._model

    def embed(self, image_bgr: np.ndarray) -> np.ndarray:
        model = self._load()
        import torch

        # Se redimensiona la imagen completa (sin recorte central) para no
        # perder los bordes del producto, p. ej. las orillas de una bandeja.
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (INPUT_SIZE, INPUT_SIZE), interpolation=cv2.INTER_AREA)
        tensor = (resized.astype(np.float32) / 255.0 - _IMAGENET_MEAN) / _IMAGENET_STD
        batch = torch.from_numpy(tensor.transpose(2, 0, 1)).unsqueeze(0)
        try:
            with torch.no_grad():
                features = model(batch)[0].numpy()
        except Exception as exc:
            raise SimilarityModelError(f"Falló el cálculo de similitud: {exc}") from exc
        return features.astype(np.float32)


# ── Cálculo ───────────────────────────────────────────────────────────────────

def _normalize(vector: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0 else vector


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(_normalize(a), _normalize(b)))


@dataclass(frozen=True)
class Calibration:
    """Escala de coseno a porcentaje para un producto modelo."""

    good_mean: float  # similitud de un producto bueno típico (→ 100 %)
    floor: float      # similitud que equivale a 0 %
    samples: int      # fotos de producto bueno usadas (0 = sin calibrar)

    @property
    def calibrated(self) -> bool:
        return self.samples > 0

    def to_percent(self, similarity: float) -> float:
        span = self.good_mean - self.floor
        if span <= 0:
            return 100.0 if similarity >= self.good_mean else 0.0
        value = (similarity - self.floor) / span * 100.0
        return float(min(100.0, max(0.0, value)))

    def to_dict(self) -> dict:
        return {
            "calibrated": self.calibrated,
            "samples": self.samples,
            "good_mean": round(self.good_mean, 4),
            "floor": round(self.floor, 4),
        }


@dataclass(frozen=True)
class ReferenceProfile:
    """Producto modelo listo para comparar: prototipo y calibración."""

    prototype: np.ndarray
    calibration: Calibration


def build_reference(
    reference: np.ndarray, good_samples: Sequence[np.ndarray] = ()
) -> ReferenceProfile:
    """
    Arma el producto modelo a partir de su vector y, si hay, de fotos de
    producto bueno.

    El prototipo es el promedio de todos los vectores (referencia + buenos). La
    calibración usa validación "dejando uno fuera": cada bueno se compara contra
    el prototipo armado SIN él, para no medir su parecido consigo mismo.
    """
    vectors = [_normalize(reference)] + [_normalize(v) for v in good_samples]
    prototype = _normalize(np.mean(vectors, axis=0))

    if not good_samples:
        return ReferenceProfile(prototype, Calibration(1.0, DEFAULT_FLOOR, 0))

    stack = np.stack(vectors)
    total = stack.sum(axis=0)
    sims = [cosine(total - stack[i], stack[i]) for i in range(1, len(vectors))]
    good_mean = float(np.mean(sims))
    good_std = float(np.std(sims))
    margin = max(MARGIN_SIGMAS * good_std, MIN_MARGIN)
    return ReferenceProfile(
        prototype, Calibration(good_mean, good_mean - margin, len(good_samples))
    )


@dataclass(frozen=True)
class SimilarityResult:
    model_id: str
    raw_similarity: float
    similarity_percent: float
    threshold_percent: float
    calibration: Calibration

    @property
    def passed(self) -> bool:
        return self.similarity_percent >= self.threshold_percent

    def to_dict(self) -> dict:
        return {
            "model_id": self.model_id,
            "similarity_percent": round(self.similarity_percent, 1),
            "passed": self.passed,
            "threshold_percent": self.threshold_percent,
            "raw_similarity": round(self.raw_similarity, 4),
            "calibration": self.calibration.to_dict(),
        }


class SimilarityService:
    """Compara imágenes contra un producto modelo. El extractor es inyectable."""

    def __init__(
        self,
        extractor_factory: Callable[[], FeatureExtractor] = EfficientNetExtractor,
        model_id: str = MODEL_ID,
    ) -> None:
        self._factory = extractor_factory
        self._extractor: Optional[FeatureExtractor] = None
        self._lock = threading.Lock()
        self.model_id = model_id

    @property
    def extractor(self) -> FeatureExtractor:
        with self._lock:
            if self._extractor is None:
                self._extractor = self._factory()
            return self._extractor

    def embed(self, image: np.ndarray) -> np.ndarray:
        return self.extractor.embed(image)

    def build_profile(
        self, reference: np.ndarray, good_samples: Sequence[np.ndarray] = ()
    ) -> ReferenceProfile:
        """Procesa el producto modelo y sus fotos buenas (se puede guardar y reutilizar)."""
        return build_reference(
            self.embed(reference), [self.embed(sample) for sample in good_samples]
        )

    def compare_with_profile(
        self,
        image: np.ndarray,
        profile: ReferenceProfile,
        threshold_percent: float = DEFAULT_THRESHOLD_PERCENT,
    ) -> SimilarityResult:
        raw = cosine(profile.prototype, self.embed(image))
        return SimilarityResult(
            model_id=self.model_id,
            raw_similarity=raw,
            similarity_percent=profile.calibration.to_percent(raw),
            threshold_percent=float(threshold_percent),
            calibration=profile.calibration,
        )

    def compare(
        self,
        image: np.ndarray,
        reference: np.ndarray,
        good_samples: Sequence[np.ndarray] = (),
        threshold_percent: float = DEFAULT_THRESHOLD_PERCENT,
    ) -> SimilarityResult:
        return self.compare_with_profile(
            image, self.build_profile(reference, good_samples), threshold_percent
        )


# Instancia global consumida por el router (el modelo se carga en el primer uso)
similarity_service = SimilarityService()
