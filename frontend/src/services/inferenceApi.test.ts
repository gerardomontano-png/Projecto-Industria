import { beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.fn();
// Solo se reemplaza api.post; normalizeApiError y el resto siguen siendo los reales.
vi.mock('./httpClient', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./httpClient')>()),
  api: { post: (...args: unknown[]) => post(...args) },
}));

import {
  parseInferenceError,
  roiParams,
  runAnomaly,
  runClassification,
  runLocalization,
  runOcr,
} from './inferenceApi';
import { normalizeApiError } from './httpClient';

const ROI = { x: 100, y: 50, width: 200, height: 150 };
const EXPECTED = { x1: 100, y1: 50, x2: 300, y2: 200 };
const image = new File([new Uint8Array([1])], 'pieza.jpg', { type: 'image/jpeg' });
const reference = new File([new Uint8Array([2])], 'referencia.jpg', { type: 'image/jpeg' });

/** Query params del último POST. */
function lastParams(): Record<string, unknown> | undefined {
  const config = post.mock.calls.at(-1)?.[2] as { params?: Record<string, unknown> } | undefined;
  return config?.params;
}

beforeEach(() => {
  post.mockReset();
});

describe('roiParams (BUG-24)', () => {
  it('convierte x, y, ancho y alto en las esquinas absolutas x1, y1, x2, y2', () => {
    expect(roiParams(ROI)).toEqual({ params: EXPECTED });
  });

  it('sin ROI no manda parámetros: se analiza la imagen completa', () => {
    expect(roiParams(undefined)).toEqual({});
  });
});

describe('las 4 tareas envían la ROI con el contrato x1, y1, x2, y2 (BUG-24)', () => {
  it('localización', async () => {
    post.mockResolvedValue({ data: { model_id: 'm', roi: [100, 50, 200, 150], detections: [] } });
    const result = await runLocalization(image, 'm', ROI);
    expect(post.mock.calls[0][0]).toBe('/inference/localization');
    expect(lastParams()).toEqual(EXPECTED);
    expect(result.roi).toEqual([100, 50, 200, 150]);
  });

  it('clasificación (conserva top_k)', async () => {
    post.mockResolvedValue({ data: { model_id: 'm', roi: [100, 50, 200, 150], predictions: [] } });
    await runClassification(image, 'm', 3, ROI);
    expect(post.mock.calls[0][0]).toBe('/inference/classification');
    expect(lastParams()).toEqual({ ...EXPECTED, top_k: 3 });
  });

  it('OCR', async () => {
    post.mockResolvedValue({ data: { model_id: 'm', roi: [100, 50, 200, 150], results: [] } });
    await runOcr(image, 'm', ROI);
    expect(post.mock.calls[0][0]).toBe('/inference/ocr');
    expect(lastParams()).toEqual(EXPECTED);
  });

  it('anomalías', async () => {
    post.mockResolvedValue({
      data: { model_id: 'm', roi: [100, 50, 200, 150], anomaly_score: 0, regions: [] },
    });
    await runAnomaly(image, reference, 'm', ROI);
    expect(post.mock.calls[0][0]).toBe('/inference/anomaly');
    expect(lastParams()).toEqual(EXPECTED);
  });

  it('ya no manda el formato anterior roi=x,y,width,height', async () => {
    post.mockResolvedValue({ data: { model_id: 'm', roi: null, detections: [] } });
    await runLocalization(image, 'm', ROI);
    expect(lastParams()).not.toHaveProperty('roi');
  });
});

describe('error de ROI inválida (BUG-29)', () => {
  const roiError = {
    status: 400,
    data: {
      detail: {
        error: 'ROI_OUT_OF_BOUNDS',
        message: 'La ROI excede el frame de 640x480.',
        field: 'roi',
      },
    },
  };

  it('parseInferenceError muestra el mensaje del backend y no uno genérico', () => {
    expect(parseInferenceError({ response: roiError })).toBe(
      'Solicitud inválida: La ROI excede el frame de 640x480.'
    );
  });

  it('el cliente HTTP también conserva el mensaje del backend', () => {
    const axiosLike = { isAxiosError: true, message: 'axios', response: roiError, config: {}, toJSON: () => ({}) };
    expect(normalizeApiError(axiosLike)).toMatchObject({
      message: 'La ROI excede el frame de 640x480.',
    });
  });

  it('los errores con detail de texto siguen igual', () => {
    expect(parseInferenceError({ response: { status: 400, data: { detail: 'Imagen vacía' } } })).toBe(
      'Solicitud inválida: Imagen vacía'
    );
  });
});
