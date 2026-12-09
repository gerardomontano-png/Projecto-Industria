// Resultado de la inspección por producto modelo, dibujado sobre la zona que se compara
// (la ROI, o la imagen completa si no hay ROI): borde verde o rojo, el % de coincidencia
// en vivo y el resultado del último producto que terminó de pasar.
import type { SimilarityReading } from '../../types';
import type { ImageFit } from '../../utils/bboxTransform';
import { formatPercent, similarityZoneRect } from '../../utils/similarityOverlay';

interface SimilarityOverlayProps {
  reading: SimilarityReading | null;
  fit: ImageFit | null;
}

const OK = '#2e9d55';
const FAIL = '#d64545';

export function SimilarityOverlay({ reading, fit }: SimilarityOverlayProps) {
  if (!fit) return null;

  if (!reading) {
    return (
      <div
        className="absolute top-3 left-3 z-10 rounded-full bg-white/90 px-3 py-1 text-[12px] font-semibold text-[#393939] shadow dark:bg-[#2E2D2D]/90 dark:text-white"
        role="status"
      >
        Comparando con el producto modelo…
      </div>
    );
  }

  const rect = similarityZoneRect(reading.roi, fit);
  const color = reading.passed ? OK : FAIL;
  const last = reading.lastProduct;
  // Si la zona empieza pegada al borde superior, la etiqueta va por dentro para no cortarse
  const labelInside = rect.top < 32;

  return (
    <div
      data-testid="similarity-overlay"
      className="pointer-events-none absolute z-10"
      style={{
        left: rect.left,
        top: rect.top,
        width: rect.width,
        height: rect.height,
        border: `3px solid ${color}`,
        borderRadius: 6,
      }}
    >
      {/* % de coincidencia en vivo, pegado a la esquina superior de la zona */}
      <div
        className={`absolute left-0 flex items-baseline gap-2 px-2 py-0.5 text-white shadow ${
          labelInside ? 'top-0 rounded-br-md' : '-top-px -translate-y-full rounded-t-md'
        }`}
        style={{ backgroundColor: color }}
        role="status"
        aria-live="polite"
      >
        <span className="text-[18px] font-bold leading-tight">
          {formatPercent(reading.similarityPercent, reading.thresholdPercent)}
        </span>
        <span className="text-[11px] font-semibold uppercase tracking-wide">
          {reading.passed ? 'Coincide' : 'No coincide'}
        </span>
        <span className="text-[11px] opacity-90">mín. {Math.round(reading.thresholdPercent)} %</span>
      </div>

      {/* Último producto que terminó de pasar */}
      {last && (
        <div
          className="absolute bottom-1 left-1 rounded-md bg-white/95 px-2 py-0.5 text-[12px] font-semibold shadow dark:bg-[#2E2D2D]/95"
          style={{ color: last.passed ? OK : FAIL }}
        >
          Último producto #{last.index}: {formatPercent(last.similarityPercent, reading.thresholdPercent)} ·{' '}
          {last.passed ? 'OK' : 'NO CUMPLE'}
        </div>
      )}

      {!reading.calibrated && (
        <div className="absolute bottom-1 right-1 rounded-md bg-[#fff4d6]/95 px-2 py-0.5 text-[11px] font-medium text-[#8a6410] shadow">
          Sin calibrar
        </div>
      )}
    </div>
  );
}
