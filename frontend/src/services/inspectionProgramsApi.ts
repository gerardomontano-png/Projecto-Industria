import { API_URL } from '../config';
import { api, isApiError } from './httpClient';

/**
 * Programas de inspección por producto modelo (backend: /inspection-programs).
 * Un programa guarda la foto del producto modelo, las fotos de producto bueno
 * para calibrar y el umbral; el activo es el que usa la inspección en vivo.
 */

interface RawProgramImage {
  id: string;
  kind: 'reference' | 'good';
  position: number;
  width: number;
  height: number;
  content_type: string;
  url: string;
}

interface RawProgram {
  id: string;
  name: string;
  camera_id: string;
  threshold_percent: number;
  roi: [number, number, number, number] | null;
  is_active: boolean;
  calibration: { calibrated: boolean; samples: number };
  images: RawProgramImage[];
}

export interface InspectionProgram {
  id: string;
  name: string;
  cameraId: string;
  thresholdPercent: number;
  isActive: boolean;
  calibrated: boolean;
  /** Fotos de producto bueno usadas para calibrar */
  goodSamples: number;
  /** URL absoluta de la foto del producto modelo */
  referenceImageUrl: string | null;
}

function toProgram(raw: RawProgram): InspectionProgram {
  const reference = raw.images.find((image) => image.kind === 'reference');
  return {
    id: raw.id,
    name: raw.name,
    cameraId: raw.camera_id,
    thresholdPercent: raw.threshold_percent,
    isActive: raw.is_active,
    calibrated: raw.calibration.calibrated,
    goodSamples: raw.calibration.samples,
    referenceImageUrl: reference ? `${API_URL}${reference.url}` : null,
  };
}

export const listPrograms = (): Promise<InspectionProgram[]> =>
  api.get<RawProgram[]>('/inspection-programs').then((r) => r.data.map(toProgram));

/** Programa activo; null si no hay ninguno (un 404 aquí es un estado normal, no un error) */
export async function getActiveProgram(): Promise<InspectionProgram | null> {
  try {
    const response = await api.get<RawProgram>('/inspection-programs/active');
    return toProgram(response.data);
  } catch (error) {
    if (isApiError(error) && error.status === 404) return null;
    throw error;
  }
}

export interface NewProgram {
  name: string;
  reference: Blob;
  referenceName?: string;
  thresholdPercent: number;
  cameraId: string;
}

export function createProgram(input: NewProgram): Promise<InspectionProgram> {
  const form = new FormData();
  form.append('name', input.name);
  form.append('reference_image', input.reference, input.referenceName ?? 'producto-modelo.jpg');
  form.append('threshold_percent', String(input.thresholdPercent));
  form.append('camera_id', input.cameraId);
  return api.post<RawProgram>('/inspection-programs', form).then((r) => toProgram(r.data));
}

export function addGoodSample(programId: string, image: Blob): Promise<InspectionProgram> {
  const form = new FormData();
  form.append('image', image, 'producto-bueno.jpg');
  return api
    .post<RawProgram>(`/inspection-programs/${programId}/good-samples`, form)
    .then((r) => toProgram(r.data));
}

export const updateThreshold = (programId: string, thresholdPercent: number): Promise<InspectionProgram> =>
  api
    .patch<RawProgram>(`/inspection-programs/${programId}`, { threshold_percent: thresholdPercent })
    .then((r) => toProgram(r.data));

export const activateProgram = (programId: string): Promise<InspectionProgram> =>
  api.post<RawProgram>(`/inspection-programs/${programId}/activate`).then((r) => toProgram(r.data));

export const deactivateProgram = (programId: string): Promise<InspectionProgram> =>
  api.post<RawProgram>(`/inspection-programs/${programId}/deactivate`).then((r) => toProgram(r.data));

export const deleteProgram = (programId: string): Promise<void> =>
  api.delete(`/inspection-programs/${programId}`).then(() => undefined);
