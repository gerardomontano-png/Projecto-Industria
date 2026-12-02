import { beforeEach, describe, expect, it } from 'vitest';
import { useLiveFrameStore } from './liveFrameStore';
import { parseFrameMetadata } from '../utils/frameMetadata';

const raw = {
  camera_id: '0',
  fps: 30,
  timestamp: 1_700_000_000.5,
  detections: [
    { class_id: 1, class_name: 'tornillo', confidence: 0.9, bbox: { x1: 10, y1: 10, x2: 50, y2: 50 } },
    { class_id: 0, class_name: 'tuerca', confidence: 0.4, bbox: { x1: 60, y1: 60, x2: 90, y2: 90 } },
    { class_id: 1, class_name: 'tornillo', confidence: 0.7, bbox: { x1: 100, y1: 10, x2: 140, y2: 50 } },
  ],
};

describe('liveFrameStore', () => {
  beforeEach(() => useLiveFrameStore.getState().reset());

  it('arranca vacío', () => {
    const s = useLiveFrameStore.getState();
    expect(s.inferenceActive).toBe(false);
    expect(s.metadata).toBeNull();
  });

  it('guarda la misma metadata que dibuja el overlay durante la inferencia', () => {
    const meta = parseFrameMetadata(raw, 7);
    useLiveFrameStore.getState().publish(true, meta);
    const s = useLiveFrameStore.getState();
    expect(s.inferenceActive).toBe(true);
    expect(s.metadata).toBe(meta);
    expect(s.metadata?.detections).toHaveLength(3);
    expect(s.metadata?.byClass.map((g) => g.className)).toEqual(['tuerca', 'tornillo']);
  });

  it('descarta la metadata fuera del modo inferencia', () => {
    useLiveFrameStore.getState().publish(false, parseFrameMetadata(raw, 1));
    expect(useLiveFrameStore.getState().metadata).toBeNull();
  });

  it('se limpia al perder el frame (reconexión o desconexión)', () => {
    useLiveFrameStore.getState().publish(true, parseFrameMetadata(raw, 1));
    useLiveFrameStore.getState().publish(true, null);
    expect(useLiveFrameStore.getState().metadata).toBeNull();
    expect(useLiveFrameStore.getState().inferenceActive).toBe(true);
  });

  it('no notifica si nada cambió', () => {
    const meta = parseFrameMetadata(raw, 1);
    useLiveFrameStore.getState().publish(true, meta);
    let calls = 0;
    const unsub = useLiveFrameStore.subscribe(() => calls++);
    useLiveFrameStore.getState().publish(true, meta);
    unsub();
    expect(calls).toBe(0);
  });
});
