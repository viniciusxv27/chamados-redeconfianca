/** Hooks das Rescisões (TanStack Query sobre src/services/modulos/rescisoes.ts). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type AcaoRescisao, type FiltrosPainel, rescisoes } from '@/services/modulos/rescisoes';

const TUDO = ['m', 'rescisoes'] as const;
const PAINEL = [...TUDO, 'painel'] as const;
const ficha = (id: number) => [...TUDO, 'ficha', id] as const;

export function usePainelRescisoes(f: FiltrosPainel) {
  return useQuery({ queryKey: [...PAINEL, f], queryFn: () => rescisoes.painel(f), placeholderData: keepPreviousData });
}

export function useFormularioRescisao(id: number, pedido: string) {
  // Sempre o que está gravado agora: um rascunho antigo guardado poderia sobrescrever a edição de outra pessoa.
  return useQuery({ queryKey: [...TUDO, 'formulario', id, pedido], queryFn: () => rescisoes.formulario(id, pedido), gcTime: 0, staleTime: Infinity });
}

export function useColaboradoresRescisao(q: string) {
  return useQuery({ queryKey: [...TUDO, 'colaboradores', q], queryFn: () => rescisoes.colaboradores(q), enabled: q.length >= 2, placeholderData: keepPreviousData });
}

export function usePreviaPrazos(p: Parameters<typeof rescisoes.previa>[0]) {
  return useQuery({ queryKey: [...TUDO, 'previa', p], queryFn: () => rescisoes.previa(p), enabled: !!p.data_desligamento, placeholderData: keepPreviousData });
}

export function useRescisao(id: number) {
  // Os links dos documentos valem 5 min: a ficha aberta se renova antes disso.
  return useQuery({ queryKey: ficha(id), queryFn: () => rescisoes.rescisao(id), enabled: id > 0, refetchInterval: 4 * 60 * 1000 });
}

export function useAcaoRescisao(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (a: AcaoRescisao) => rescisoes.agir(id, a),
    onSuccess: (r) => {
      if (r.rescisao) cliente.setQueryData(ficha(id), r.rescisao);
      void cliente.invalidateQueries({ queryKey: PAINEL });
    },
  });
}

/** Lançar, editar e configurar: no fim, o módulo é lido de novo. */
export function useGravarRescisao<A, R>(fn: (a: A) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => void cliente.invalidateQueries({ queryKey: TUDO, predicate: (c) => c.queryKey[2] !== 'formulario' }),
  });
}

export const useConfiguracoesRescisoes = () => useQuery({ queryKey: [...TUDO, 'configuracoes'], queryFn: rescisoes.configuracoes });
