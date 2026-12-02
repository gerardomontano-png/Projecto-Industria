import { describe, expect, it } from 'vitest';
import { createDetectionHold } from './detectionHold';
import { parseFrameMetadata } from './frameMetadata';

const PERSON = {
  class_id: 0,
  class_name: 'person',
  confidence: 0.88,
  bbox: { x1: 10, y1: 20, x2: 110, y2: 220 },
};

function frame(seq: number, status: string | undefined, withPerson = false) {
  return parseFrameMetadata(
    { detections: withPerson ? [PERSON] : [], ...(status ? { detections_status: status } : {}) },
    seq
  );
}

describe('parseFrameMetadata · detections_status', () => {
  it('lee el estado del backend y marca de qué frame son las detecciones', () => {
    const m = frame(5, 'skipped');
    expect(m.detectionsStatus).toBe('skipped');
    expect(m.detectionsFromSequence).toBe(5);
  });

  it('null si el backend no lo manda; unknown si es un valor nuevo', () => {
    expect(frame(0, undefined).detectionsStatus).toBeNull();
    expect(frame(0, 'algo_nuevo').detectionsStatus).toBe('unknown');
  });
});

describe('createDetectionHold', () => {
  it('conserva las detecciones del último ok en frames skipped/busy/timeout', () => {
    const hold = createDetectionHold(1_000);
    const ok = hold.apply(frame(1, 'ok', true), 0);
    expect(ok.detections).toHaveLength(1);

    for (const [seq, status] of [[2, 'skipped'], [3, 'busy'], [4, 'timeout']] as const) {
      const m = hold.apply(frame(seq, status), 100 * seq);
      expect(m.sequence).toBe(seq);
      expect(m.detections).toBe(ok.detections);
      expect(m.byClass).toBe(ok.byClass);
      expect(m.detectionsFromSequence).toBe(1);
    }
  });

  it('un ok sin detecciones sí limpia (de verdad no hay objetos)', () => {
    const hold = createDetectionHold();
    hold.apply(frame(1, 'ok', true), 0);
    const empty = hold.apply(frame(2, 'ok'), 10);
    expect(empty.detections).toEqual([]);
    expect(hold.apply(frame(3, 'skipped'), 20).detections).toEqual([]);
  });

  it('deja de conservar pasado el tope de antigüedad', () => {
    const hold = createDetectionHold(1_000);
    hold.apply(frame(1, 'ok', true), 0);
    expect(hold.apply(frame(2, 'timeout'), 1_000).detections).toHaveLength(1);
    expect(hold.apply(frame(3, 'timeout'), 1_001).detections).toEqual([]);
  });

  it('roi_out_of_frame y disabled limpian y olvidan la última inferencia', () => {
    for (const status of ['roi_out_of_frame', 'disabled', 'algo_nuevo']) {
      const hold = createDetectionHold();
      hold.apply(frame(1, 'ok', true), 0);
      expect(hold.apply(frame(2, status), 10).detections).toEqual([]);
      expect(hold.apply(frame(3, 'skipped'), 20).detections).toEqual([]);
    }
  });

  it('sin detections_status (backend viejo) se comporta como antes', () => {
    const hold = createDetectionHold();
    expect(hold.apply(frame(1, undefined, true), 0).detections).toHaveLength(1);
    expect(hold.apply(frame(2, undefined), 10).detections).toEqual([]);
  });

  it('reset olvida la última inferencia', () => {
    const hold = createDetectionHold();
    hold.apply(frame(1, 'ok', true), 0);
    hold.reset();
    expect(hold.apply(frame(2, 'skipped'), 10).detections).toEqual([]);
  });
});
