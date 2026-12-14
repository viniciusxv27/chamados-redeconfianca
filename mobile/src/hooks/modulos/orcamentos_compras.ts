/** Hooks dos Orçamentos de Compras (TanStack Query sobre src/services/modulos/orcamentos_compras.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type AcaoPedido, type Feito, type Filtros, orcamentosCompras, type Pedido } from '@/services/modulos/orcamentos_compras';

/** Os links dos anexos valem 5 min: a ficha aberta se renova antes disso. */
const RENOVAR_LINKS = 4 * 60 * 1000;

const chaves = {
  tudo: ['m', 'orcamentos_compras'] as const,
  listas: ['m', 'orcamentos_compras', 'lista'] as const,
  pedido: (id: number) => ['m', 'orcamentos_compras', 'pedido', id] as const,
  analises: ['m', 'orcamentos_compras', 'analises'] as const,
  configuracoes: ['m', 'orcamentos_compras', 'configuracoes'] as const,
};

export function useListaCompras(f: Filtros) {
  return useInfiniteQuery({
    queryKey: [...chaves.listas, f],
    queryFn: ({ pageParam }) => orcamentosCompras.lista(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
    placeholderData: keepPreviousData,
  });
}

export function useFormularioCompras() {
  return useQuery({ queryKey: [...chaves.tudo, 'formulario'], queryFn: orcamentosCompras.formulario, staleTime: 5 * 60 * 1000 });
}

export function usePedidoCompra(id: number) {
  return useQuery({ queryKey: chaves.pedido(id), queryFn: () => orcamentosCompras.pedido(id), enabled: id > 0, refetchInterval: RENOVAR_LINKS });
}

function useGravarPedido<A>(id: number, fn: (a: A) => Promise<Feito & { pedido: Pedido }>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => {
      cliente.setQueryData(chaves.pedido(id), r.pedido);
      void cliente.invalidateQueries({ queryKey: chaves.listas });
      void cliente.invalidateQueries({ queryKey: chaves.analises });
    },
  });
}

export const useAcaoPedido = (id: number) => useGravarPedido(id, (a: AcaoPedido) => orcamentosCompras.agir(id, a));
export const useAnalisarPedido = (id: number) => useGravarPedido(id, () => orcamentosCompras.analisarPedido(id));

export function useHistoricoAnalises(modo: string, q: string) {
  return useQuery({ queryKey: [...chaves.analises, 'historico', modo, q], queryFn: () => orcamentosCompras.historico(modo, q), placeholderData: keepPreviousData });
}

export function useIndicadores() {
  return useQuery({ queryKey: [...chaves.tudo, 'indicadores'], queryFn: orcamentosCompras.indicadores, staleTime: 30 * 60 * 1000 });
}

export function useAnalise(id: number) {
  return useQuery({ queryKey: [...chaves.analises, id], queryFn: () => orcamentosCompras.analise(id), enabled: id > 0 });
}

export function useConfiguracoesCompras() {
  return useQuery({ queryKey: chaves.configuracoes, queryFn: () => orcamentosCompras.configuracoes(false) });
}

/** "Atualizar lista": busca os grupos do WhatsApp de novo (o servidor guarda por 10 min). */
export function useAtualizarGrupos() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: () => orcamentosCompras.configuracoes(true), onSuccess: (r) => cliente.setQueryData(chaves.configuracoes, r) });
}

/** Lançar, análise avulsa e configurações: no fim, o módulo é lido de novo. */
export function useGravarCompras<A, R>(fn: (a: A) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void cliente.invalidateQueries({ queryKey: chaves.tudo }) });
}
