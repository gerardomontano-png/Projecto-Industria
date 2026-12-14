import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  activateProgram,
  addGoodSample,
  createProgram,
  deactivateProgram,
  deleteProgram,
  getActiveProgram,
  listPrograms,
  updateThreshold,
  type InspectionProgram,
  type NewProgram,
} from '../services/inspectionProgramsApi';
import { queryKeys } from '../services/queryClient';

const EMPTY: InspectionProgram[] = [];

/** Programas de inspección guardados y el activo (null si no hay). */
export function useInspectionPrograms() {
  const list = useQuery({
    queryKey: queryKeys.inspectionPrograms,
    queryFn: listPrograms,
    meta: { errorTitle: 'No se pudieron cargar los productos modelo' },
  });
  const active = useQuery({
    queryKey: queryKeys.activeInspectionProgram,
    queryFn: getActiveProgram,
    meta: { errorTitle: 'No se pudo cargar el producto modelo activo' },
  });
  return {
    programs: list.data ?? EMPTY,
    activeProgram: active.data ?? null,
    isLoading: list.isPending || active.isPending,
  };
}

/** Programa activo, para decidir el modo de la inspección en vivo. */
export function useActiveInspectionProgram(): InspectionProgram | null {
  const { data } = useQuery({
    queryKey: queryKeys.activeInspectionProgram,
    queryFn: getActiveProgram,
    meta: { errorTitle: 'No se pudo cargar el producto modelo activo' },
  });
  return data ?? null;
}

/** Acciones sobre los programas; todas refrescan la lista y el activo al terminar. */
export function useInspectionProgramActions() {
  const client = useQueryClient();
  const refresh = () => client.invalidateQueries({ queryKey: queryKeys.inspectionPrograms });

  const create = useMutation({
    // Crear desde la pantalla principal deja el programa listo para inspeccionar
    mutationFn: async (input: NewProgram) => activateProgram((await createProgram(input)).id),
    onSettled: refresh,
    meta: { errorTitle: 'No se pudo guardar el producto modelo' },
  });
  const addGood = useMutation({
    mutationFn: ({ programId, image }: { programId: string; image: Blob }) =>
      addGoodSample(programId, image),
    onSettled: refresh,
    meta: { errorTitle: 'No se pudo agregar la foto de producto bueno' },
  });
  const setThreshold = useMutation({
    mutationFn: ({ programId, threshold }: { programId: string; threshold: number }) =>
      updateThreshold(programId, threshold),
    onSettled: refresh,
    meta: { errorTitle: 'No se pudo cambiar el umbral' },
  });
  const activate = useMutation({
    mutationFn: activateProgram,
    onSettled: refresh,
    meta: { errorTitle: 'No se pudo activar el producto modelo' },
  });
  const deactivate = useMutation({
    mutationFn: deactivateProgram,
    onSettled: refresh,
    meta: { errorTitle: 'No se pudo desactivar el producto modelo' },
  });
  const remove = useMutation({
    mutationFn: deleteProgram,
    onSettled: refresh,
    meta: { errorTitle: 'No se pudo borrar el producto modelo' },
  });
  return { create, addGood, setThreshold, activate, deactivate, remove };
}
