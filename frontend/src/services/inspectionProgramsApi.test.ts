import { beforeEach, describe, expect, it, vi } from 'vitest';

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() }));
vi.mock('./httpClient', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./httpClient')>()),
  api: http,
}));

import { ApiError } from './httpClient';
import { API_URL } from '../config';
import {
  addGoodSample,
  createProgram,
  getActiveProgram,
  listPrograms,
  updateThreshold,
} from './inspectionProgramsApi';

const RAW = {
  id: 'p1',
  name: 'Galletas',
  camera_id: '0',
  threshold_percent: 80,
  roi: null,
  is_active: true,
  calibration: { calibrated: true, samples: 4 },
  images: [
    { id: 'g1', kind: 'good', position: 0, width: 10, height: 10, content_type: 'image/jpeg', url: '/inspection-programs/p1/images/g1' },
    { id: 'r1', kind: 'reference', position: 0, width: 10, height: 10, content_type: 'image/png', url: '/inspection-programs/p1/images/r1' },
  ],
};

beforeEach(() => {
  Object.values(http).forEach((fn) => fn.mockReset());
});

describe('inspectionProgramsApi', () => {
  it('convierte el programa y arma la URL absoluta de la foto modelo', async () => {
    http.get.mockResolvedValue({ data: [RAW] });
    expect(await listPrograms()).toEqual([
      {
        id: 'p1',
        name: 'Galletas',
        cameraId: '0',
        thresholdPercent: 80,
        isActive: true,
        calibrated: true,
        goodSamples: 4,
        referenceImageUrl: `${API_URL}/inspection-programs/p1/images/r1`,
      },
    ]);
  });

  it('sin programa activo (404) devuelve null en vez de error', async () => {
    http.get.mockRejectedValue(new ApiError('no', 'http', { status: 404, data: {} }));
    expect(await getActiveProgram()).toBeNull();
  });

  it('otros errores al pedir el activo se propagan', async () => {
    const error = new ApiError('caído', 'network');
    http.get.mockRejectedValue(error);
    await expect(getActiveProgram()).rejects.toBe(error);
  });

  it('crear manda nombre, foto, umbral y cámara en el formulario', async () => {
    http.post.mockResolvedValue({ data: RAW });
    const foto = new Blob([new Uint8Array([1])], { type: 'image/jpeg' });
    await createProgram({ name: 'Galletas', reference: foto, referenceName: 'modelo.jpg', thresholdPercent: 85, cameraId: '0' });
    const [url, form] = http.post.mock.calls[0] as [string, FormData];
    expect(url).toBe('/inspection-programs');
    expect(form.get('name')).toBe('Galletas');
    expect(form.get('threshold_percent')).toBe('85');
    expect(form.get('camera_id')).toBe('0');
    expect((form.get('reference_image') as File).name).toBe('modelo.jpg');
  });

  it('agregar producto bueno usa el endpoint del programa', async () => {
    http.post.mockResolvedValue({ data: RAW });
    await addGoodSample('p1', new Blob([new Uint8Array([1])]));
    const [url, form] = http.post.mock.calls[0] as [string, FormData];
    expect(url).toBe('/inspection-programs/p1/good-samples');
    expect(form.get('image')).toBeInstanceOf(Blob);
  });

  it('cambiar el umbral manda solo threshold_percent', async () => {
    http.patch.mockResolvedValue({ data: RAW });
    await updateThreshold('p1', 90);
    expect(http.patch).toHaveBeenCalledWith('/inspection-programs/p1', { threshold_percent: 90 });
  });
});
