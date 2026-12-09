import { describe, expect, it } from 'vitest';
import { createDetectionHold } from './detectionHold';
import { parseFrameMetadata, parseSimilarity } from './frameMetadata';

const RAW = {
  program_id: 'p1',
  program_name: 'Galletas',
  similarity_percent: 86.4,
  passed: true,
  threshold_percent: 80,
  calibrated: true,
  roi: [80, 60, 240, 180],
  present: true,
  products_counted: 3,
  last_product: { index: 3, similarity_percent: 29.3, passed: false, finished_at: 1765232100.5 },
};

describe('parseSimilarity', () => {
  it('convierte la similitud del backend al formato de React', () => {
    expect(parseSimilarity(RAW)).toEqual({
      programId: 'p1',
      programName: 'Galletas',
      similarityPercent: 86.4,
      passed: true,
      thresholdPercent: 80,
      calibrated: true,
      roi: [80, 60, 240, 180],
      present: true,
      productsCounted: 3,
      lastProduct: { index: 3, similarityPercent: 29.3, passed: false, finishedAt: 1765232100500 },
    });
  });

  it('sin similitud o sin porcentaje devuelve null', () => {
    expect(parseSimilarity(undefined)).toBeNull();
    expect(parseSimilarity({ program_id: 'p1' })).toBeNull();
  });

  it('tolera campos faltantes o inválidos', () => {
    const reading = parseSimilarity({ similarity_percent: 150, roi: [1, 2], last_product: null });
    expect(reading?.similarityPercent).toBe(100);
    expect(reading?.roi).toBeNull();
    expect(reading?.lastProduct).toBeNull();
    expect(reading?.thresholdPercent).toBe(80);
    expect(reading?.passed).toBe(false);
  });

  it('viaja dentro de la metadata del frame', () => {
    expect(parseFrameMetadata({ similarity: RAW }, 1).similarity?.similarityPercent).toBe(86.4);
    expect(parseFrameMetadata({ fps: 30 }, 1).similarity).toBeNull();
  });
});

describe('la similitud se conserva en los frames que no se analizan', () => {
  it('un frame omitido muestra la última similitud', () => {
    const hold = createDetectionHold();
    hold.apply(parseFrameMetadata({ detections_status: 'ok', similarity: RAW }, 1), 0);
    const omitido = hold.apply(parseFrameMetadata({ detections_status: 'skipped' }, 2), 10);
    expect(omitido.similarity?.similarityPercent).toBe(86.4);
  });

  it('un frame nuevo analizado reemplaza la similitud', () => {
    const hold = createDetectionHold();
    hold.apply(parseFrameMetadata({ detections_status: 'ok', similarity: RAW }, 1), 0);
    const nuevo = hold.apply(
      parseFrameMetadata({ detections_status: 'ok', similarity: { ...RAW, similarity_percent: 40 } }, 2),
      10
    );
    expect(nuevo.similarity?.similarityPercent).toBe(40);
  });
});
