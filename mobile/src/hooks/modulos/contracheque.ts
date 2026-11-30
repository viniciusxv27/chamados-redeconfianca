/** Hooks do módulo Contracheque (TanStack Query sobre src/services/modulos/contracheque.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { contracheque, contrachequeAdmin, type HoleriteDetalhe } from '@/services/modulos/contracheque';

export const chavesContracheque = {
  inicio: ['m', 'contracheque', 'inicio'] as const,
  detalhe: (id: number) => ['m', 'contracheque', 'detalhe', id] as const,
  informe: (id: number) => ['m', 'contracheque', 'informe', id] as const,
};

export function useContracheques() {
  return useQuery({ queryKey: chavesContracheque.inicio, queryFn: contracheque.inicio });
}

/** O detalhe traz links de PDF que valem 5 min: refaz a busca depois de 4 min parado. */
export function useContracheque(id: number) {
  return useQuery({ queryKey: chavesContracheque.detalhe(id), queryFn: () => contracheque.detalhe(id), enabled: id > 0, staleTime: 4 * 60_000 });
}

export function useInforme(id: number) {
  return useQuery({ queryKey: chavesContracheque.informe(id), queryFn: () => contracheque.informe(id), enabled: id > 0, staleTime: 4 * 60_000 });
}

export function useAssinarContracheque(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (assinatura: string) => contracheque.assinar(id, assinatura),
    onSuccess: (detalhe: HoleriteDetalhe) => {
      cliente.setQueryData(chavesContracheque.detalhe(id), detalhe);
      void cliente.invalidateQueries({ queryKey: chavesContracheque.inicio });
    },
  });
}

// ── Administração ───────────────────────────────────────────────────────────

const A = ['m', 'contracheque', 'admin'] as const;
const proxima = (ultima: { tem_mais: boolean; pagina: number }) => (ultima.tem_mais ? ultima.pagina + 1 : undefined);

export function usePainelContracheque() {
  return useQuery({ queryKey: [...A, 'painel'], queryFn: contrachequeAdmin.painel });
}

export function usePessoasContracheque(ativo = true) {
  return useQuery({ queryKey: [...A, 'pessoas'], queryFn: contrachequeAdmin.pessoas, enabled: ativo, staleTime: 10 * 60_000 });
}

export function useHoleritesAdmin(f: { q?: string; ano?: number; mes?: number; assinado?: '1' | '0' }) {
  return useInfiniteQuery({
    queryKey: [...A, 'holerites', f],
    queryFn: ({ pageParam }) => contrachequeAdmin.holerites(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useInformesAdmin(f: { q?: string; ano?: number }) {
  return useInfiniteQuery({
    queryKey: [...A, 'informes', f],
    queryFn: ({ pageParam }) => contrachequeAdmin.informes(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

/** O link do relatório vale 5 min: refaz depois de 4 min parado. */
export function useAssinaturas(mes?: number, ano?: number) {
  return useQuery({ queryKey: [...A, 'assinaturas', mes ?? 0, ano ?? 0], queryFn: () => contrachequeAdmin.assinaturas(mes, ano), staleTime: 4 * 60_000, placeholderData: keepPreviousData });
}

/** Toda ação da administração muda listas, contas e o "meus holerites": recarrega o módulo inteiro. */
export function useAcaoContracheque<TArg, TRes>(fn: (a: TArg) => Promise<TRes>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'contracheque'] }) });
}
