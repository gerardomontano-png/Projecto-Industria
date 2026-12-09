// Inspección por producto modelo desde la pantalla principal: subir (o tomar de la
// cámara) la foto del producto impecable, fijar el umbral y calibrar con fotos de
// producto bueno. El programa activo es el que usa "Iniciar inspección".
import { useEffect, useMemo, useState, type ChangeEvent } from 'react';
import { ButtonCommon } from '../CommonComponents';
import {
  useInspectionProgramActions,
  useInspectionPrograms,
} from '../../hooks/useInspectionPrograms';
import type { InspectionProgram } from '../../services/inspectionProgramsApi';

interface ProductModelPanelProps {
  cameraId: string;
  /** Recorta del video la zona de la ROI (o el frame completo si no hay ROI) */
  captureZone: () => Promise<Blob | null>;
  hasRoi: boolean;
}

const DEFAULT_THRESHOLD = 80;
const card = 'bg-white rounded-3xl py-3.5 px-4 flex flex-col gap-2 dark:bg-[#2E2D2D] dark:text-white';
const label = 'text-[12px] font-medium text-[#6b7280] dark:text-[#d1d5db]';
const input =
  'h-8 rounded-lg border border-[#e2e5ea] bg-white px-2 text-[13px] text-[#393939] dark:bg-[#393939] dark:text-white dark:border-[#6D6D6D]';

/** URL de vista previa de un Blob, liberada al cambiar o desmontar */
function usePreview(blob: Blob | null): string | null {
  const url = useMemo(() => (blob ? URL.createObjectURL(blob) : null), [blob]);
  useEffect(() => () => {
    if (url) URL.revokeObjectURL(url);
  }, [url]);
  return url;
}

function ActiveProgram({
  program,
  onAddGood,
  addingGood,
}: {
  program: InspectionProgram;
  onAddGood: () => void;
  addingGood: boolean;
}) {
  const { setThreshold, deactivate, remove } = useInspectionProgramActions();
  const [threshold, setThresholdValue] = useState(String(program.thresholdPercent));
  const parsed = Number(threshold);
  const thresholdValid = threshold.trim() !== '' && parsed >= 0 && parsed <= 100;

  return (
    <section className={card} data-testid="active-program">
      <p className="text-[14px] font-semibold">Producto modelo activo</p>
      <div className="flex gap-3">
        {program.referenceImageUrl && (
          <img
            src={program.referenceImageUrl}
            alt={`Producto modelo ${program.name}`}
            className="h-20 w-20 shrink-0 rounded-lg border border-[#e2e5ea] object-contain bg-[#F7F7F7]"
          />
        )}
        <div className="flex min-w-0 flex-col gap-1 text-[13px]">
          <span className="truncate font-semibold">{program.name}</span>
          <span className={program.calibrated ? 'text-[#2e9d55]' : 'text-[#8a6410]'}>
            {program.calibrated
              ? `Calibrado con ${program.goodSamples} foto(s) de producto bueno`
              : 'Sin calibrar: agrega fotos de producto bueno para un % más confiable'}
          </span>
        </div>
      </div>

      <div className="flex items-end gap-2">
        <label className="flex flex-col gap-1">
          <span className={label}>Umbral para aprobar (%)</span>
          <input
            type="number"
            min={0}
            max={100}
            value={threshold}
            onChange={(e) => setThresholdValue(e.target.value)}
            className={`${input} w-24`}
          />
        </label>
        <ButtonCommon
          variant="secondary"
          disabled={!thresholdValid || parsed === program.thresholdPercent || setThreshold.isPending}
          onClick={() => setThreshold.mutate({ programId: program.id, threshold: parsed })}
        >
          Guardar umbral
        </ButtonCommon>
      </div>

      <div className="flex flex-wrap gap-2">
        <ButtonCommon variant="primary2nd" disabled={addingGood} onClick={onAddGood}>
          {addingGood ? 'Agregando…' : 'Agregar producto bueno (captura)'}
        </ButtonCommon>
        <ButtonCommon variant="secondary" onClick={() => deactivate.mutate(program.id)}>
          Desactivar
        </ButtonCommon>
        <ButtonCommon variant="secondary" onClick={() => remove.mutate(program.id)}>
          Borrar
        </ButtonCommon>
      </div>
      <p className="text-[11px] text-[#6b7280] dark:text-[#d1d5db]">
        Para calibrar: coloca un producto bueno en la zona de la ROI y pulsa "Agregar producto bueno".
        Repite con 5 a 10 productos buenos distintos.
      </p>
    </section>
  );
}

export function ProductModelPanel({ cameraId, captureZone, hasRoi }: ProductModelPanelProps) {
  const { programs, activeProgram, isLoading } = useInspectionPrograms();
  const { create, addGood, activate } = useInspectionProgramActions();

  const [name, setName] = useState('');
  const [reference, setReference] = useState<Blob | null>(null);
  const [referenceName, setReferenceName] = useState<string>('producto-modelo.jpg');
  const [threshold, setThreshold] = useState(String(DEFAULT_THRESHOLD));
  const [captureError, setCaptureError] = useState<string | null>(null);
  const preview = usePreview(reference);

  const parsedThreshold = Number(threshold);
  const canSave =
    name.trim() !== '' &&
    reference !== null &&
    threshold.trim() !== '' &&
    parsedThreshold >= 0 &&
    parsedThreshold <= 100 &&
    !create.isPending;

  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] ?? null;
    setReference(file);
    if (file) setReferenceName(file.name);
    setCaptureError(null);
  };

  const fromCamera = async () => {
    const blob = await captureZone();
    if (!blob) {
      setCaptureError('Todavía no hay imagen de la cámara.');
      return;
    }
    setReference(blob);
    setReferenceName('captura-camara.jpg');
    setCaptureError(null);
  };

  const addGoodFromCamera = async () => {
    if (!activeProgram) return;
    const blob = await captureZone();
    if (!blob) {
      setCaptureError('Todavía no hay imagen de la cámara.');
      return;
    }
    setCaptureError(null);
    addGood.mutate({ programId: activeProgram.id, image: blob });
  };

  const save = () => {
    if (!reference) return;
    create.mutate(
      {
        name: name.trim(),
        reference,
        referenceName,
        thresholdPercent: parsedThreshold,
        cameraId,
      },
      {
        onSuccess: () => {
          setName('');
          setReference(null);
          setThreshold(String(DEFAULT_THRESHOLD));
        },
      }
    );
  };

  const others = programs.filter((p) => !p.isActive);

  return (
    <div className="flex w-full flex-col gap-3" data-testid="product-model-panel">
      {!hasRoi && (
        <p className="rounded-lg bg-[rgba(224,160,32,0.12)] px-3 py-2 text-[12px] font-medium text-[#8a6410]">
          Dibuja una ROI sobre el video donde pasa el producto: se comparará solo esa zona.
          Sin ROI se compara la imagen completa.
        </p>
      )}
      {captureError && <p className="text-[12px] text-[#d64545]">{captureError}</p>}

      {isLoading ? (
        <p className="text-[13px] text-[#6b7280]">Cargando…</p>
      ) : activeProgram ? (
        <ActiveProgram
          key={activeProgram.id}
          program={activeProgram}
          onAddGood={addGoodFromCamera}
          addingGood={addGood.isPending}
        />
      ) : (
        <p className="text-[13px] text-[#6b7280] dark:text-[#d1d5db]">
          No hay producto modelo activo: "Iniciar inspección" usará el modelo de detección.
        </p>
      )}

      {others.length > 0 && (
        <section className={card}>
          <p className="text-[14px] font-semibold">Otros productos modelo</p>
          <ul className="flex flex-col gap-1">
            {others.map((program) => (
              <li key={program.id} className="flex items-center justify-between gap-2 text-[13px]">
                <span className="truncate">{program.name}</span>
                <ButtonCommon variant="secondary" onClick={() => activate.mutate(program.id)}>
                  Usar este
                </ButtonCommon>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className={card}>
        <p className="text-[14px] font-semibold">Nuevo producto modelo</p>
        <label className="flex flex-col gap-1">
          <span className={label}>Nombre</span>
          <input
            value={name}
            maxLength={100}
            placeholder="Ej. Galletas bandeja 12 pz"
            onChange={(e) => setName(e.target.value)}
            className={input}
          />
        </label>

        <div className="flex flex-col gap-1">
          <span className={label}>Foto del producto impecable</span>
          <div className="flex flex-wrap items-center gap-2">
            <label className="cursor-pointer rounded-full border border-[#e2e5ea] px-3 py-1 text-[13px] hover:bg-[#F7F7F7] dark:hover:bg-[#393939]">
              Subir foto
              <input type="file" accept="image/*" className="hidden" onChange={onFile} aria-label="Subir foto del producto modelo" />
            </label>
            <ButtonCommon variant="secondary" onClick={fromCamera}>
              Tomar de la cámara {hasRoi ? '(zona ROI)' : ''}
            </ButtonCommon>
          </div>
          {preview && (
            <img
              src={preview}
              alt="Vista previa del producto modelo"
              className="mt-1 h-28 w-full rounded-lg border border-[#e2e5ea] object-contain bg-[#F7F7F7]"
            />
          )}
        </div>

        <label className="flex flex-col gap-1">
          <span className={label}>Umbral para aprobar (%)</span>
          <input
            type="number"
            min={0}
            max={100}
            value={threshold}
            onChange={(e) => setThreshold(e.target.value)}
            className={`${input} w-24`}
          />
        </label>

        <ButtonCommon variant="primary2nd" disabled={!canSave} onClick={save}>
          {create.isPending ? 'Guardando…' : 'Guardar y activar'}
        </ButtonCommon>
      </section>
    </div>
  );
}
