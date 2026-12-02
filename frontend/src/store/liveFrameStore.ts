/**
 * BUG-13: metadata del frame que se está mostrando en el monitoreo en vivo.
 *
 * LiveViewer publica aquí el mismo `frameMetadata` que useCameraStream usa para
 * dibujar el overlay, y el panel de resultados lo lee. Así el panel lista
 * exactamente las detecciones del frame visible.
 *
 * Va en un store (y no en estado de MainPanel) porque cambia en cada frame (~30 fps):
 * solo el panel que se suscribe vuelve a renderizar, no toda la pantalla.
 */
import { create } from 'zustand';
import type { FrameMetadata } from '../types';

export interface LiveFrameState {
  /** true si el stream activo es de inferencia (el overlay puede tener detecciones) */
  inferenceActive: boolean;
  /** Metadata del frame visible; null si no hay frame (sin stream, reconectando, detenido) */
  metadata: FrameMetadata | null;
  publish: (inferenceActive: boolean, metadata: FrameMetadata | null) => void;
  reset: () => void;
}

export const useLiveFrameStore = create<LiveFrameState>()((set, get) => ({
  inferenceActive: false,
  metadata: null,
  publish: (inferenceActive, metadata) => {
    // En modo stream (sin modelo) no hay detecciones que listar
    const next = inferenceActive ? metadata : null;
    const state = get();
    if (state.inferenceActive === inferenceActive && state.metadata === next) return;
    set({ inferenceActive, metadata: next });
  },
  reset: () => set({ inferenceActive: false, metadata: null }),
}));
