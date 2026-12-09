/**
 * Evita que overlay y panel parpadeen entre "hay detecciones" y "0 detecciones".
 *
 * El backend no infiere en todos los frames (infer_every_n_frames, inferencia ocupada
 * o que tardó demasiado): esos frames llegan con detections = [] y
 * detections_status 'skipped' | 'busy' | 'timeout'. Esa lista vacía significa
 * "este frame no se analizó", no "no hay objetos". Aquí se conservan las detecciones
 * de la última inferencia válida ('ok') en esos frames, con un tope de antigüedad para
 * no dejar cajas viejas si el modelo deja de responder.
 *
 * Se aplica a cada frame en orden de llegada (antes del FrameBuffer, que descarta
 * frames), para no perder un frame 'ok'.
 */
import type { DetectionsStatus, FrameMetadata } from '../types';

/** Tiempo máximo que se conservan las detecciones de la última inferencia válida */
export const DEFAULT_HOLD_MAX_AGE_MS = 1_000;

/** Estados en los que el frame no se analizó y conviene mostrar la última inferencia */
const NOT_INFERRED: ReadonlySet<DetectionsStatus> = new Set(['skipped', 'busy', 'timeout']);

export interface DetectionHold {
  /** Devuelve la metadata a mostrar para este frame (la misma u otra con detecciones conservadas) */
  apply(metadata: FrameMetadata, now?: number): FrameMetadata;
  /** Olvida la última inferencia (reconexión, cambio de stream) */
  reset(): void;
}

export function createDetectionHold(maxAgeMs = DEFAULT_HOLD_MAX_AGE_MS): DetectionHold {
  let last: FrameMetadata | null = null;
  let lastAt = 0;

  return {
    apply(metadata, now = Date.now()) {
      const status = metadata.detectionsStatus;

      // 'ok' o el backend no mandó el campo (compatibilidad): son las detecciones de este frame
      if (status === null || status === 'ok') {
        last = metadata;
        lastAt = now;
        return metadata;
      }

      if (NOT_INFERRED.has(status)) {
        if (last && now - lastAt <= maxAgeMs) {
          return {
            ...metadata,
            detections: last.detections,
            byClass: last.byClass,
            sourceSize: last.sourceSize,
            detectionsFromSequence: last.detectionsFromSequence,
            similarity: metadata.similarity ?? last.similarity ?? null,
          };
        }
        return metadata;
      }

      // 'roi_out_of_frame', 'disabled' o desconocido: no hay detecciones válidas
      last = null;
      return metadata;
    },
    reset() {
      last = null;
      lastAt = 0;
    },
  };
}
