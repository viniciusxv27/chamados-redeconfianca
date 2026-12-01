/** Hooks do módulo Fibras (TanStack Query sobre src/services/modulos/fibras.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type AcaoOrdem, type FichaFibra, type FiltroFibras, fibras, type ListaFibras, type PodeFibras, type RespostaVenda } from '@/services/modulos/fibras';

export const chavesFibras = {
  tudo: ['m', 'fibras'] as const,
  lista: (f: FiltroFibras) => ['m', 'fibras', 'lista', f] as const,
  venda: (id: number) => ['m', 'fibras', 'venda', id] as const,
  chat: (id: number) => ['m', 'fibras', 'chat', id] as const,
  pedido: (id: number) => ['m', 'fibras', 'pedido', id] as const,
  validacao: ['m', 'fibras', 'validacao'] as const,
};

export function useListaFibras(f: FiltroFibras) {
  return useInfiniteQuery({
    queryKey: chavesFibras.lista(f),
    queryFn: ({ pageParam }) => fibras.lista(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima: ListaFibras) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
    placeholderData: keepPreviousData,
  });
}

/** O que a pessoa pode em Fibras, da lista já carregada (o servidor confere de novo em cada ação). */
export function usePodeFibras(): PodeFibras | null {
  const cliente = useQueryClient();
  for (const [, d] of cliente.getQueriesData<{ pages: ListaFibras[] }>({ queryKey: ['m', 'fibras', 'lista'] })) {
    const pode = d?.pages?.[0]?.pode;
    if (pode) return pode;
  }
  return null;
}

export function useVendaFibra(id: number) {
  return useQuery({ queryKey: chavesFibras.venda(id), queryFn: () => fibras.venda(id), enabled: id > 0 });
}

/** Ações na venda: a resposta traz a ficha nova, que vai direto para o cache; a lista é recarregada. */
export function useAcaoVenda(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (fazer: () => Promise<RespostaVenda>) => fazer(),
    onSuccess: (r) => {
      cliente.setQueryData<FichaFibra>(chavesFibras.venda(id), r.venda);
      void cliente.invalidateQueries({ queryKey: ['m', 'fibras', 'lista'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'fibras', 'relatorio'] });
    },
  });
}

export function useChatFibra(id: number) {
  return useQuery({ queryKey: chavesFibras.chat(id), queryFn: () => fibras.chat(id), enabled: id > 0, refetchInterval: 20000 });
}

export function useEnviarChat(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (texto: string) => fibras.enviarChat(id, texto),
    onSuccess: (r) => cliente.setQueryData(chavesFibras.chat(id), r),
  });
}

export function useRelatorioFibras(de?: string, ate?: string) {
  return useQuery({ queryKey: ['m', 'fibras', 'relatorio', de ?? '', ate ?? ''], queryFn: () => fibras.relatorio(de, ate), placeholderData: keepPreviousData });
}

export function useInconsistencias() {
  return useQuery({ queryKey: ['m', 'fibras', 'inconsistencias'], queryFn: fibras.inconsistencias });
}

export function useValidacao() {
  return useQuery({ queryKey: chavesFibras.validacao, queryFn: fibras.validacao });
}

export function useResultadoValidacao(f: { aba: 'go' | 'nl'; status?: string; busca?: string }) {
  return useInfiniteQuery({
    queryKey: ['m', 'fibras', 'resultado', f],
    queryFn: ({ pageParam }) => fibras.resultado(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: (u) => (u.tem_mais ? u.pagina + 1 : undefined),
    placeholderData: keepPreviousData,
  });
}

export function useBaseValidacao(tipo: 'go' | 'an' | 'lj') {
  return useQuery({ queryKey: ['m', 'fibras', 'base', tipo], queryFn: () => fibras.base(tipo) });
}

/** Depois de cruzar, importar, sincronizar ou mexer em lojas/ajustes, tudo de Fibras pode ter mudado. */
export function useRecarregarFibras() {
  const cliente = useQueryClient();
  return () => void cliente.invalidateQueries({ queryKey: chavesFibras.tudo });
}

export function usePedidoValidacao(id: number) {
  return useQuery({ queryKey: chavesFibras.pedido(id), queryFn: () => fibras.pedido(id), enabled: id > 0 });
}

export function useAjustarOrdem(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (a: { acao: AcaoOrdem; ordem?: string; comentario?: string }) => fibras.ajustarOrdem(id, a.acao, a.ordem, a.comentario),
    onSuccess: (r) => {
      cliente.setQueryData(chavesFibras.pedido(id), r.pedido);
      void cliente.invalidateQueries({ queryKey: chavesFibras.tudo, predicate: (q) => q.queryKey[2] !== 'pedido' });
    },
  });
}

export function useAcessosFibras() {
  return useQuery({ queryKey: ['m', 'fibras', 'acessos'], queryFn: fibras.acessos });
}

export function usePessoasFibras(busca: string) {
  return useQuery({ queryKey: ['m', 'fibras', 'pessoas', busca], queryFn: () => fibras.pessoas(busca), enabled: busca.trim().length >= 2, placeholderData: keepPreviousData });
}

export function useSalvarAcesso() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: fibras.salvarAcesso,
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: ['m', 'fibras', 'acessos'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'fibras', 'pessoas'] });
    },
  });
}
