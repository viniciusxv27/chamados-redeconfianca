/** Hooks do módulo Cartões (TanStack Query sobre src/services/modulos/cartoes.ts). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { cartoes, type FiltroPainel } from '@/services/modulos/cartoes';

export const chavesCartoes = {
  tudo: ['m', 'cartoes'] as const,
  painel: (f: FiltroPainel) => ['m', 'cartoes', 'painel', f] as const,
  opcoes: ['m', 'cartoes', 'opcoes'] as const,
  extrato: (id: number, p: object) => ['m', 'cartoes', 'extrato', id, p] as const,
  faturaGeral: ['m', 'cartoes', 'fatura'] as const,
  faturaCartao: (id: number, geral: boolean) => ['m', 'cartoes', 'fatura', id, geral] as const,
  resgates: (q: string) => ['m', 'cartoes', 'resgates', q] as const,
  acessos: ['m', 'cartoes', 'acessos'] as const,
};

export function usePainelCartoes(f: FiltroPainel) {
  return useQuery({ queryKey: chavesCartoes.painel(f), queryFn: () => cartoes.painel(f), placeholderData: keepPreviousData });
}

export function useOpcoesCartoes() {
  return useQuery({ queryKey: chavesCartoes.opcoes, queryFn: cartoes.opcoes, staleTime: 5 * 60 * 1000 });
}

export function useExtratoCartao(id: number, p: { de?: string; ate?: string }) {
  return useQuery({ queryKey: chavesCartoes.extrato(id, p), queryFn: () => cartoes.extrato(id, p), enabled: id > 0, placeholderData: keepPreviousData });
}

export function useFaturaGeral() {
  return useQuery({ queryKey: chavesCartoes.faturaGeral, queryFn: cartoes.faturaGeral });
}

export function useFaturaCartao(id: number, geral: boolean) {
  return useQuery({ queryKey: chavesCartoes.faturaCartao(id, geral), queryFn: () => cartoes.faturaCartao(id, geral), enabled: id > 0 });
}

export function useAcessosCartoes() {
  return useQuery({ queryKey: chavesCartoes.acessos, queryFn: cartoes.acessos });
}

/** Compras do Mercadinho para ligar ao gasto (só busca com a caixa marcada). */
export function useResgatesMercadinho(q: string, ligado: boolean) {
  return useQuery({ queryKey: chavesCartoes.resgates(q), queryFn: () => cartoes.resgates(q), enabled: ligado, placeholderData: keepPreviousData });
}

/** Qualquer gravação do módulo: no fim, tudo dos Cartões é lido de novo. */
export function useAcaoCartoes<A, R>(fn: (a: A) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesCartoes.tudo }) });
}
