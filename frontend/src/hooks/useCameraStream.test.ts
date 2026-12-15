import { describe, expect, it } from 'vitest';
import { buildWsUrl } from './useCameraStream';

const ROI = { x1: 80, y1: 60, x2: 240, y2: 180 };

describe('buildWsUrl', () => {
  it('modo similitud: /ws/similarity-stream con la ROI en píxeles', () => {
    const url = new URL(buildWsUrl('0', { mode: 'similarity' }, ROI));
    expect(url.pathname).toBe('/ws/similarity-stream');
    expect(url.searchParams.get('camera_id')).toBe('0');
    expect(url.searchParams.get('x1')).toBe('80');
    expect(url.searchParams.get('y2')).toBe('180');
    expect(url.searchParams.has('model_id')).toBe(false);
  });

  it('modo similitud sin ROI compara el frame completo', () => {
    const url = new URL(buildWsUrl('0', { mode: 'similarity' }, null));
    expect(url.searchParams.has('x1')).toBe(false);
  });

  it('modo inferencia sigue igual', () => {
    const url = new URL(buildWsUrl('0', { mode: 'inference', modelId: 'yolo' }, ROI));
    expect(url.pathname).toBe('/ws/inference-stream');
    expect(url.searchParams.get('model_id')).toBe('yolo');
    expect(url.searchParams.get('x2')).toBe('240');
  });

  it('solo video no manda ROI', () => {
    const url = new URL(buildWsUrl('0', { mode: 'stream' }, ROI));
    expect(url.pathname).toBe('/ws/stream');
    expect(url.searchParams.has('x1')).toBe(false);
  });
});
