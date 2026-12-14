"""
Detección del paso de cada producto a partir de la curva de similitud.

La línea no avisa cuándo hay una bandeja en posición, así que se usa la propia
similitud contra el producto modelo:

    sin producto ──(sube y se mantiene ≥ presencia)──▶ producto pasando
         ▲                                                   │ guarda el máximo
         └──────(baja y se mantiene < presencia − margen)────┘ → resultado

Mientras pasa un producto se guarda la similitud máxima, que es el momento en
que quedó mejor alineado. Cuando sale, ese máximo es su resultado: aprobado si
alcanza el umbral del programa.

Se necesitan varias lecturas seguidas para entrar o salir (`min_frames`) y la
salida usa un margen por debajo de la presencia (histéresis), para que una
lectura suelta o un valor que oscila en el límite no cuente productos de más.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# Bajo a propósito: un producto MUY defectuoso tiene poca similitud y aun así debe
# contarse como producto (y salir NO CUMPLE). La banda vacía queda en ~0 % con
# calibración. Con 50 %, una bandeja con 3 galletas faltantes (~27 %) pasaba
# inadvertida como si la banda siguiera vacía.
DEFAULT_PRESENCE_PERCENT = 15.0
DEFAULT_EXIT_MARGIN = 5.0
DEFAULT_MIN_FRAMES = 2


@dataclass(frozen=True)
class ProductResult:
    index: int                # número de producto en esta sesión (1, 2, 3…)
    similarity_percent: float  # máximo alcanzado mientras pasaba
    passed: bool
    finished_at: float        # momento (epoch, s) en que terminó de pasar

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "similarity_percent": round(self.similarity_percent, 1),
            "passed": self.passed,
            "finished_at": self.finished_at,
        }


@dataclass
class ProductPassTracker:
    threshold_percent: float
    presence_percent: float = DEFAULT_PRESENCE_PERCENT
    exit_margin: float = DEFAULT_EXIT_MARGIN
    min_frames: int = DEFAULT_MIN_FRAMES

    present: bool = False
    peak_percent: Optional[float] = None
    last_product: Optional[ProductResult] = None
    products_counted: int = 0
    _streak: int = field(default=0, repr=False)

    def update(self, similarity_percent: float, now: float) -> Optional[ProductResult]:
        """
        Registra una lectura. Devuelve el resultado del producto si acaba de
        terminar de pasar; si no, None.
        """
        if not self.present:
            if similarity_percent >= self.presence_percent:
                self._streak += 1
                self.peak_percent = max(self.peak_percent or 0.0, similarity_percent)
                if self._streak >= self.min_frames:
                    self.present = True
                    self._streak = 0
            else:
                self._streak = 0
                self.peak_percent = None
            return None

        self.peak_percent = max(self.peak_percent or 0.0, similarity_percent)
        if similarity_percent < self.presence_percent - self.exit_margin:
            self._streak += 1
            if self._streak >= self.min_frames:
                return self._finish(now)
        else:
            self._streak = 0
        return None

    def _finish(self, now: float) -> ProductResult:
        peak = self.peak_percent or 0.0
        self.products_counted += 1
        self.last_product = ProductResult(
            index=self.products_counted,
            similarity_percent=peak,
            passed=peak >= self.threshold_percent,
            finished_at=now,
        )
        self.present = False
        self.peak_percent = None
        self._streak = 0
        return self.last_product

    def snapshot(self) -> dict:
        return {
            "present": self.present,
            "current_peak_percent": None if self.peak_percent is None else round(self.peak_percent, 1),
            "presence_percent": self.presence_percent,
            "products_counted": self.products_counted,
            "last_product": None if self.last_product is None else self.last_product.to_dict(),
        }
