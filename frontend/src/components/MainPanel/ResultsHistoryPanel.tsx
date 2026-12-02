// BUG-13: el panel lista las detecciones del frame que se ve en pantalla, las mismas
// que dibuja el overlay (frameMetadata de useCameraStream), agrupadas por clase (byClass).
// Antes mostraba datos fijos (mockResults) y nunca recibía la metadata real.
import type { ReactNode } from 'react';
import type { FrameMetadata } from '../../types';
import type { AccuracyLevel } from '../../store/detectionColorStore';
import { useDetectionColorStore } from '../../store/detectionColorStore';
import { useJobStore } from '../../store/jobStore';
import { useLiveFrameStore } from '../../store/liveFrameStore';
import { colorForClass, colorForConfidence, labelTextColor } from '../../utils/detectionColors';

interface FrameDetectionsProps {
  /** Metadata del frame visible; null si aún no hay frame */
  metadata: FrameMetadata | null;
  /** Hay una inspección en curso (job running) */
  isInspecting: boolean;
  /** El stream activo es de inferencia (modelo de localización) */
  inferenceActive: boolean;
  /** Niveles de confianza configurados (mismos colores que la etiqueta del overlay) */
  accuracyLevels?: AccuracyLevel[];
  /**
   * Prefijo de los data-testid. El panel "Frames" usa 'results-panel'; otra vista
   * (p. ej. la pestaña Detección) usa uno distinto para no duplicar selectores en E2E.
   */
  testIdPrefix?: string;
}

function formatTime(ms: number): string {
  const d = new Date(ms);
  const pad = (n: number, len = 2) => String(n).padStart(len, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`;
}

function percent(confidence: number): string {
  return `${Math.round(confidence * 100)}%`;
}

function EmptyState({ message, testId }: { message: string; testId: string }) {
  return (
    <p data-testid={testId} className="px-2 py-6 text-center text-[12px] text-[#9aa3af]">
      {message}
    </p>
  );
}

/** Lista de detecciones del frame visible, agrupadas por clase, con sus estados vacíos */
export function FrameDetections({
  metadata,
  isInspecting,
  inferenceActive,
  accuracyLevels,
  testIdPrefix = 'results-panel',
}: FrameDetectionsProps) {
  const tid = (suffix: string) => `${testIdPrefix}-${suffix}`;
  const emptyId = tid('empty');
  let body: ReactNode;

  if (!isInspecting) {
    body = <EmptyState message="Inicia la inspección para ver las detecciones." testId={emptyId} />;
  } else if (!inferenceActive) {
    body = <EmptyState message="El modelo seleccionado no genera detecciones en vivo." testId={emptyId} />;
  } else if (!metadata) {
    body = <EmptyState message="Esperando frames…" testId={emptyId} />;
  } else {
    const total = metadata.detections.length;
    body = (
      <div
        data-testid={tid('frame')}
        data-frame-sequence={metadata.sequence}
        data-detection-count={total}
        data-detections-from={metadata.detectionsFromSequence}
        data-detections-status={metadata.detectionsStatus ?? undefined}
        className="flex flex-col gap-2.5"
      >
        <div className="rounded-lg bg-[#F7F7F7] dark:bg-[#6D6D6D] px-3 py-2 text-[12px] text-[#393939] dark:text-white">
          <div className="flex justify-between font-semibold">
            <span>Frame #{metadata.sequence}</span>
            <span>{formatTime(metadata.capturedAt)}</span>
          </div>
          <div className="flex justify-between text-[11px] text-[#6b7280] dark:text-[#d1d5db]">
            <span>
              {total} {total === 1 ? 'detección' : 'detecciones'}
            </span>
            {metadata.fps > 0 && <span>{metadata.fps.toFixed(1)} fps</span>}
          </div>
          {/* El backend no infiere en todos los frames: indica de qué frame son las detecciones */}
          {total > 0 && (
            <div className="text-[11px] text-[#6b7280] dark:text-[#d1d5db]">
              Inferencia del frame #{metadata.detectionsFromSequence}
            </div>
          )}
        </div>

        {metadata.detectionsStatus === 'roi_out_of_frame' ? (
          <EmptyState message="La ROI activa no cabe en el frame; ajústala para detectar." testId={emptyId} />
        ) : total === 0 ? (
          <EmptyState message="Sin detecciones en este frame." testId={emptyId} />
        ) : (
          metadata.byClass.map((group) => {
            const classColor = colorForClass(group.classId);
            return (
              <section
                key={group.classId}
                data-testid={tid('class')}
                data-class-id={group.classId}
                className="rounded-lg overflow-hidden shrink-0 border border-[#ececec] dark:border-[#4a4a4a]"
              >
                <header className="flex items-center justify-between gap-2 px-2 py-1.5">
                  <span className="flex items-center gap-1.5 min-w-0">
                    <span
                      aria-hidden="true"
                      className="block w-2.5 h-2.5 rounded-sm shrink-0"
                      style={{ backgroundColor: classColor }}
                    />
                    <span className="truncate text-[12px] font-semibold text-[#393939] dark:text-white">
                      {group.className}
                    </span>
                  </span>
                  <span className="text-[11px] text-[#9aa3af] shrink-0">
                    ×{group.detections.length} · máx {percent(group.maxConfidence)}
                  </span>
                </header>
                <ul className="flex flex-col">
                  {group.detections.map((det, i) => {
                    const badge = accuracyLevels
                      ? colorForConfidence(det.confidence, accuracyLevels)
                      : classColor;
                    const { x1, y1, x2, y2 } = det.bbox;
                    return (
                      <li
                        key={`${group.classId}-${i}`}
                        data-testid={tid('detection')}
                        className="flex items-center justify-between px-2 py-1 text-[11px] border-t border-[#f1f1f1] dark:border-[#4a4a4a]"
                      >
                        <span
                          className="font-bold py-0.5 px-2 rounded-full"
                          style={{ backgroundColor: badge, color: labelTextColor(badge) }}
                        >
                          {percent(det.confidence)}
                        </span>
                        <span className="text-[#9aa3af] tabular-nums">
                          ({Math.round(x1)}, {Math.round(y1)}) – ({Math.round(x2)}, {Math.round(y2)})
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })
        )}
      </div>
    );
  }

  return body;
}

/** Panel lateral "Frames" (presentacional) */
export function ResultsHistoryPanel(props: FrameDetectionsProps) {
  return (
    <aside
      data-testid="results-panel"
      className="bg-white dark:bg-[#2e2d2d] rounded-[10px] flex flex-col h-screen min-h-0"
    >
      <div className="flex items-center justify-between px-4 py-3.5">
        <span className="text-[18px] font-semibold text-[#393939] dark:text-white">Frames</span>
      </div>
      <div className="flex flex-col gap-2.5 flex-1 min-h-0 px-2 pb-2 overflow-y-auto">
        <FrameDetections {...props} />
      </div>
    </aside>
  );
}

/**
 * Versión conectada de FrameDetections: lee el frame visible del store. Solo el
 * componente que la usa se vuelve a renderizar en cada frame, no MainPanel completo.
 */
export function LiveFrameDetections({ testIdPrefix }: { testIdPrefix?: string }) {
  const metadata = useLiveFrameStore((s) => s.metadata);
  const inferenceActive = useLiveFrameStore((s) => s.inferenceActive);
  const isInspecting = useJobStore((s) => s.job.status === 'running');
  const accuracyLevels = useDetectionColorStore((s) => s.levels);
  return (
    <FrameDetections
      metadata={metadata}
      isInspecting={isInspecting}
      inferenceActive={inferenceActive}
      accuracyLevels={accuracyLevels}
      testIdPrefix={testIdPrefix}
    />
  );
}

/** Panel lateral "Frames" conectado al frame en vivo */
export function LiveResultsPanel() {
  const metadata = useLiveFrameStore((s) => s.metadata);
  const inferenceActive = useLiveFrameStore((s) => s.inferenceActive);
  const isInspecting = useJobStore((s) => s.job.status === 'running');
  const accuracyLevels = useDetectionColorStore((s) => s.levels);
  return (
    <ResultsHistoryPanel
      metadata={metadata}
      isInspecting={isInspecting}
      inferenceActive={inferenceActive}
      accuracyLevels={accuracyLevels}
    />
  );
}
