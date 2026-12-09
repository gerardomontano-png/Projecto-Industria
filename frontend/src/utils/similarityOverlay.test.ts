import { describe, expect, it } from 'vitest';
import { computeContainFit } from './bboxTransform';
import { formatPercent, similarityZoneRect } from './similarityOverlay';

const FRAME = { width: 640, height: 480 };

describe('similarityZoneRect', () => {
  it('sin ROI cubre toda la imagen visible (sin las franjas)', () => {
    const fit = computeContainFit({ width: 1200, height: 600 }, FRAME);
    expect(similarityZoneRect(null, fit)).toEqual({ left: 200, top: 0, width: 800, height: 600 });
  });

  it('lleva la ROI del frame a pantalla con la escala y el desplazamiento del letterbox', () => {
    // 1200×600 con frame 640×480: escala 1.25 y franjas de 200 px a los lados
    const fit = computeContainFit({ width: 1200, height: 600 }, FRAME);
    expect(similarityZoneRect([160, 120, 480, 360], fit)).toEqual({
      left: 400,
      top: 150,
      width: 400,
      height: 300,
    });
  });

  it('con franjas arriba y abajo desplaza en vertical', () => {
    const fit = computeContainFit({ width: 400, height: 600 }, FRAME);
    expect(similarityZoneRect([0, 0, 640, 480], fit)).toEqual({ left: 0, top: 150, width: 400, height: 300 });
  });

  it('una ROI invertida no produce tamaños negativos', () => {
    const fit = computeContainFit({ width: 640, height: 480 }, FRAME);
    const rect = similarityZoneRect([100, 100, 50, 50], fit);
    expect(rect.width).toBe(0);
    expect(rect.height).toBe(0);
  });
});

describe('formatPercent', () => {
  it('redondea a enteros', () => {
    expect(formatPercent(86.4, 80)).toBe('86 %');
    expect(formatPercent(0, 80)).toBe('0 %');
  });

  it('muestra un decimal cuando se redondearía justo al umbral', () => {
    expect(formatPercent(79.6, 80)).toBe('79.6 %');
    expect(formatPercent(80.3, 80)).toBe('80.3 %');
  });
});
