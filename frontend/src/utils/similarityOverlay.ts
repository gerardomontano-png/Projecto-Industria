/**
 * Dónde dibujar el resultado de similitud sobre el video.
 *
 * El backend informa la zona que comparó en píxeles del frame ([x1, y1, x2, y2]) o
 * null si comparó el frame completo. El video se dibuja con letterbox (computeContainFit),
 * así que la zona se lleva a píxeles de pantalla con la misma escala y desplazamiento.
 */
import type { ImageFit } from './bboxTransform';

export interface OverlayRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export function similarityZoneRect(
  roi: readonly [number, number, number, number] | null,
  fit: ImageFit
): OverlayRect {
  if (!roi) {
    return { left: fit.dx, top: fit.dy, width: fit.dw, height: fit.dh };
  }
  const [x1, y1, x2, y2] = roi;
  return {
    left: fit.dx + x1 * fit.scale,
    top: fit.dy + y1 * fit.scale,
    width: Math.max(0, (x2 - x1) * fit.scale),
    height: Math.max(0, (y2 - y1) * fit.scale),
  };
}

/** Texto corto del porcentaje: sin decimales salvo cerca del umbral, donde importan. */
export function formatPercent(value: number, threshold: number): string {
  const rounded = Math.round(value);
  if (Math.abs(value - threshold) < 1 && rounded === Math.round(threshold)) {
    return `${value.toFixed(1)} %`;
  }
  return `${rounded} %`;
}
