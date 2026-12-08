/**
 * Geometría del editor de ROIs (ROICanvas) con letterbox.
 *
 * El video se dibuja "contain" dentro del canvas, así que puede haber franjas a
 * los lados o arriba y abajo. Los ROIs se guardan normalizados (0–1) respecto a
 * la IMAGEN, no al canvas: es lo que espera roiToBackendParams al pasarlos a
 * píxeles del frame. Por eso tanto el mouse como el dibujo pasan por el área
 * donde realmente está la imagen.
 */

/** Rectángulo del canvas (px CSS) donde se dibuja la imagen. */
export interface ImageArea {
  dx: number;
  dy: number;
  dw: number;
  dh: number;
}

export interface NormPoint {
  nx: number;
  ny: number;
}

export interface CanvasRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Área cuando aún no hay frame: la imagen ocupa todo el canvas. */
export function fullCanvasArea(width: number, height: number): ImageArea {
  return { dx: 0, dy: 0, dw: width, dh: height };
}

/**
 * Punto del canvas (px CSS, relativo a su esquina) → coordenada normalizada de la
 * imagen. Si el punto cae en una franja, se recorta al borde de la imagen.
 */
export function pointToImageNorm(x: number, y: number, area: ImageArea): NormPoint {
  if (area.dw <= 0 || area.dh <= 0) return { nx: 0, ny: 0 };
  const clampedX = Math.max(area.dx, Math.min(area.dx + area.dw, x));
  const clampedY = Math.max(area.dy, Math.min(area.dy + area.dh, y));
  return {
    nx: (clampedX - area.dx) / area.dw,
    ny: (clampedY - area.dy) / area.dh,
  };
}

/** Rectángulo normalizado de la imagen → rectángulo en px del canvas, para dibujarlo. */
export function imageNormToCanvasRect(
  rect: { x: number; y: number; width: number; height: number },
  area: ImageArea
): CanvasRect {
  return {
    x: area.dx + rect.x * area.dw,
    y: area.dy + rect.y * area.dh,
    width: rect.width * area.dw,
    height: rect.height * area.dh,
  };
}
