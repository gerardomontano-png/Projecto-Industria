import { describe, expect, it } from 'vitest';
import { computeContainFit } from './bboxTransform';
import { fullCanvasArea, imageNormToCanvasRect, pointToImageNorm } from './roiCanvasGeometry';
import { roiToBackendParams } from './roiUtils';

const FRAME = { width: 640, height: 480 };

/** Simula un arrastre del mouse de (ax, ay) a (bx, by) y devuelve lo que se manda al backend. */
function dragToBackend(
  display: { width: number; height: number },
  [ax, ay]: [number, number],
  [bx, by]: [number, number]
) {
  const area = computeContainFit(display, FRAME);
  const a = pointToImageNorm(ax, ay, area);
  const b = pointToImageNorm(bx, by, area);
  const roi = {
    x: Math.min(a.nx, b.nx),
    y: Math.min(a.ny, b.ny),
    width: Math.abs(b.nx - a.nx),
    height: Math.abs(b.ny - a.ny),
  };
  return roiToBackendParams(roi, FRAME);
}

/** Punto del canvas que corresponde a un porcentaje de la imagen visible. */
function pointAt(display: { width: number; height: number }, px: number, py: number) {
  const area = computeContainFit(display, FRAME);
  return [area.dx + px * area.dw, area.dy + py * area.dh] as [number, number];
}

describe('ROI con letterbox (BUG-21)', () => {
  it('canvas más ancho que el video: envía la zona dibujada sobre la imagen', () => {
    // 1200×600 con frame 4:3 → franjas de 200 px a cada lado
    const display = { width: 1200, height: 600 };
    const params = dragToBackend(display, pointAt(display, 0.25, 0.25), pointAt(display, 0.75, 0.75));
    expect(params).toEqual({ x1: 160, y1: 120, x2: 480, y2: 360 });
  });

  it('canvas más alto que el video: envía la zona dibujada sobre la imagen', () => {
    // 400×600 con frame 4:3 → franjas de 150 px arriba y abajo
    const display = { width: 400, height: 600 };
    const params = dragToBackend(display, pointAt(display, 0.25, 0.25), pointAt(display, 0.75, 0.75));
    expect(params).toEqual({ x1: 160, y1: 120, x2: 480, y2: 360 });
  });

  it('caso de QA: área visible de 1440×900 con frame de 640×480', () => {
    const display = { width: 1440, height: 900 };
    const params = dragToBackend(display, pointAt(display, 0.25, 0.25), pointAt(display, 0.75, 0.75));
    expect(Math.abs(params.x1 - 160)).toBeLessThanOrEqual(4);
    expect(Math.abs(params.y1 - 120)).toBeLessThanOrEqual(4);
    expect(Math.abs(params.x2 - 480)).toBeLessThanOrEqual(4);
    expect(Math.abs(params.y2 - 360)).toBeLessThanOrEqual(4);
  });

  it('un dibujo que empieza en la franja negra se recorta al borde de la imagen', () => {
    const display = { width: 1200, height: 600 };
    // x = 50 está dentro de la franja izquierda (la imagen empieza en x = 200)
    const params = dragToBackend(display, [50, 0], pointAt(display, 0.5, 0.5));
    expect(params).toEqual({ x1: 0, y1: 0, x2: 320, y2: 240 });
  });

  it('un punto fuera de la imagen por cualquier lado queda dentro de [0, 1]', () => {
    const area = computeContainFit({ width: 1200, height: 600 }, FRAME);
    expect(pointToImageNorm(-30, -30, area)).toEqual({ nx: 0, ny: 0 });
    expect(pointToImageNorm(5000, 5000, area)).toEqual({ nx: 1, ny: 1 });
  });

  it('sin letterbox, la imagen ocupa todo el canvas', () => {
    const area = fullCanvasArea(800, 600);
    expect(pointToImageNorm(200, 150, area)).toEqual({ nx: 0.25, ny: 0.25 });
  });
});

describe('dibujo del ROI sobre la imagen', () => {
  it('dibuja el ROI dentro del área de la imagen, no del canvas completo', () => {
    const area = computeContainFit({ width: 1200, height: 600 }, FRAME);
    expect(imageNormToCanvasRect({ x: 0.25, y: 0.25, width: 0.5, height: 0.5 }, area)).toEqual({
      x: 400,
      y: 150,
      width: 400,
      height: 300,
    });
  });

  it('lo que se dibuja y lo que se guarda son la misma zona (ida y vuelta)', () => {
    const area = computeContainFit({ width: 1200, height: 600 }, FRAME);
    const drawn = imageNormToCanvasRect({ x: 0.1, y: 0.2, width: 0.3, height: 0.4 }, area);
    const topLeft = pointToImageNorm(drawn.x, drawn.y, area);
    const bottomRight = pointToImageNorm(drawn.x + drawn.width, drawn.y + drawn.height, area);
    expect(topLeft.nx).toBeCloseTo(0.1);
    expect(topLeft.ny).toBeCloseTo(0.2);
    expect(bottomRight.nx).toBeCloseTo(0.4);
    expect(bottomRight.ny).toBeCloseTo(0.6);
  });
});
