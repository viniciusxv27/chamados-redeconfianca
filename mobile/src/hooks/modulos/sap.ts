/** Hooks do módulo Visão SAP (TanStack Query sobre src/services/modulos/sap.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type FiltroAuditoria, type FiltroEstoque, type FiltroVendas, type SalvarGestores, sap } from '@/services/modulos/sap';

const proxima = (ultima: { tem_mais: boolean; pagina: number }) => (ultima.tem_mais ? ultima.pagina + 1 : undefined);
/** O estoque só muda a cada carga do SAP (2 a 3 por dia). */
const CARGA = 5 * 60_000;

const AUDITORIA = ['m', 'sap', 'auditoria'] as const;
const GESTORES = ['m', 'sap', 'gestores'] as const;

export function useInicioSap() {
  return useQuery({ queryKey: ['m', 'sap', 'inicio'], queryFn: sap.inicio });
}

export function useAuditoria(f: FiltroAuditoria) {
  return useInfiniteQuery({
    queryKey: [...AUDITORIA, 'lista', f],
    queryFn: ({ pageParam }) => sap.auditoria(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function usePainelSap(f: FiltroAuditoria) {
  return useQuery({ queryKey: [...AUDITORIA, 'painel', f], queryFn: () => sap.painel(f), placeholderData: keepPreviousData });
}

export function useFichaSap(id: number) {
  return useQuery({ queryKey: [...AUDITORIA, 'ficha', id], queryFn: () => sap.ficha(id), enabled: id > 0 });
}

/** Marcar muda lista, abas, painel e ficha juntos. */
export function useMarcarLinha() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ id, resolvida, observacao }: { id: number; resolvida: boolean; observacao?: string }) => sap.marcar(id, resolvida, observacao),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: AUDITORIA }),
  });
}

export function useAtualizarSap() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: sap.atualizar, onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'sap'] }) });
}

export function useGestoresSap() {
  return useQuery({ queryKey: GESTORES, queryFn: sap.gestores });
}

export function useSalvarGestores() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: (corpo: SalvarGestores) => sap.salvarGestores(corpo), onSuccess: (r) => cliente.setQueryData(GESTORES, r) });
}

export function useAberturaEstoque(lp: boolean, loja?: string) {
  return useQuery({ queryKey: ['m', 'sap', 'estoque', lp, 'abertura', loja], queryFn: () => sap.abertura(lp, loja), placeholderData: keepPreviousData, staleTime: CARGA });
}

export function useListaEstoque(lp: boolean, f: FiltroEstoque) {
  return useInfiniteQuery({
    queryKey: ['m', 'sap', 'estoque', lp, 'lista', f],
    queryFn: ({ pageParam }) => sap.lista(lp, f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    enabled: f.aba !== 'inicio',
    staleTime: CARGA,
    // Só no mesmo formato: as linhas de uma aba não servem para o cartão da outra.
    placeholderData: (anterior) => (anterior?.pages[0]?.aba === f.aba ? anterior : undefined),
  });
}

export function useProdutoSap(lp: boolean, material: string, minha?: string) {
  return useQuery({ queryKey: ['m', 'sap', 'estoque', lp, 'produto', material, minha], queryFn: () => sap.produto(lp, material, minha), enabled: !!material, staleTime: CARGA });
}

export function useUnidadesSap(lp: boolean, p: { centro: string; material: string; modo: string; minha?: string }) {
  return useQuery({ queryKey: ['m', 'sap', 'estoque', lp, 'unidades', p], queryFn: () => sap.unidades(lp, p), enabled: !!p.centro && !!p.material, staleTime: CARGA });
}

export function useSugestoesSap(lp: boolean, q: string, categoria?: string) {
  return useQuery({ queryKey: ['m', 'sap', 'estoque', lp, 'sugestoes', q, categoria], queryFn: () => sap.sugestoes(lp, q, categoria), enabled: q.length >= 2, staleTime: CARGA });
}

export function useExportarEstoque() {
  return useMutation({ mutationFn: ({ tipo, filtro }: { tipo: 'detalhado' | 'reposicao'; filtro: Partial<FiltroEstoque> }) => sap.exportar(tipo, filtro) });
}

export function useVouchers(f: { q?: string; data?: string }) {
  return useInfiniteQuery({
    queryKey: ['m', 'sap', 'vouchers', f],
    queryFn: ({ pageParam }) => sap.vouchers(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

/** Todas as vendas do SAP (a ZS103 ao vivo; a web guarda 2 min). */
export function useVendasSap(f: FiltroVendas) {
  return useInfiniteQuery({
    queryKey: ['m', 'sap', 'vendas', f],
    queryFn: ({ pageParam }) => sap.vendas(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  });
}
