/** Hooks do módulo Financeiro (TanStack Query sobre src/services/modulos/financeiro.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { financeiro, type FiltroNotas, type FiltroTitulos, type FiltroVendasReceber, type TipoTitulo } from '@/services/modulos/financeiro';

const proxima = (ultima: { tem_mais: boolean; pagina: number }) => (ultima.tem_mais ? ultima.pagina + 1 : undefined);

export const chavesFinanceiro = {
  tudo: ['m', 'financeiro'] as const,
  painel: ['m', 'financeiro', 'painel'] as const,
  opcoes: (tipo?: TipoTitulo) => ['m', 'financeiro', 'opcoes', tipo ?? 'todos'] as const,
  titulos: (f: FiltroTitulos) => ['m', 'financeiro', 'titulos', f] as const,
  titulo: (id: number) => ['m', 'financeiro', 'titulo', id] as const,
  baixas: (tipo: TipoTitulo, f: Record<string, string | undefined>) => ['m', 'financeiro', 'baixas', tipo, f] as const,
  caixa: (loja?: number) => ['m', 'financeiro', 'caixa', loja ?? 0] as const,
  bancos: ['m', 'financeiro', 'bancos'] as const,
  extrato: (id: number, f: object) => ['m', 'financeiro', 'extrato', id, f] as const,
  plano: ['m', 'financeiro', 'plano'] as const,
  auditoria: (f: object) => ['m', 'financeiro', 'auditoria', f] as const,
  fechamento: (dia?: string) => ['m', 'financeiro', 'fechamento', dia ?? 'ontem'] as const,
  notas: (f: FiltroNotas) => ['m', 'financeiro', 'notas', f] as const,
  nota: (id: number) => ['m', 'financeiro', 'nota', id] as const,
};

export function usePainelFinanceiro() {
  return useQuery({ queryKey: chavesFinanceiro.painel, queryFn: financeiro.painel });
}

export function useOpcoesFinanceiro(tipo?: TipoTitulo) {
  return useQuery({ queryKey: chavesFinanceiro.opcoes(tipo), queryFn: () => financeiro.opcoes(tipo), staleTime: 5 * 60 * 1000 });
}

export function useTitulos(f: FiltroTitulos) {
  return useInfiniteQuery({
    queryKey: chavesFinanceiro.titulos(f),
    queryFn: ({ pageParam }) => financeiro.titulos(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useTitulo(id: number) {
  return useQuery({ queryKey: chavesFinanceiro.titulo(id), queryFn: () => financeiro.titulo(id), enabled: id > 0 });
}

/** Vendas a receber (Agora Cred e Renova), 50 por página. */
export function useVendasReceber(f: FiltroVendasReceber) {
  return useInfiniteQuery({
    queryKey: ['m', 'financeiro', 'receber-vendas', f],
    queryFn: ({ pageParam }) => financeiro.vendasReceber(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useBaixas(tipo: TipoTitulo, f: Record<string, string | undefined>) {
  return useQuery({ queryKey: chavesFinanceiro.baixas(tipo, f), queryFn: () => financeiro.baixas(tipo, f), placeholderData: keepPreviousData });
}

export function useCaixa(loja?: number) {
  return useQuery({ queryKey: chavesFinanceiro.caixa(loja), queryFn: () => financeiro.caixa(loja), placeholderData: keepPreviousData });
}

export function useBancos() {
  return useQuery({ queryKey: chavesFinanceiro.bancos, queryFn: financeiro.bancos });
}

export function useExtrato(id: number, f: { de?: string; ate?: string; estornados?: string }) {
  return useQuery({ queryKey: chavesFinanceiro.extrato(id, f), queryFn: () => financeiro.extrato(id, f), enabled: id > 0, placeholderData: keepPreviousData });
}

export function usePlano() {
  return useQuery({ queryKey: chavesFinanceiro.plano, queryFn: financeiro.plano });
}

export function useAuditoria(f: { q?: string; area?: string; acao?: string }) {
  return useInfiniteQuery({
    queryKey: chavesFinanceiro.auditoria(f),
    queryFn: ({ pageParam }) => financeiro.auditoria(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useFechamento(dia?: string) {
  return useQuery({ queryKey: chavesFinanceiro.fechamento(dia), queryFn: () => financeiro.fechamento(dia), placeholderData: keepPreviousData });
}

export function useNotas(f: FiltroNotas) {
  return useInfiniteQuery({
    queryKey: chavesFinanceiro.notas(f),
    queryFn: ({ pageParam }) => financeiro.notas(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useNota(id: number) {
  return useQuery({ queryKey: chavesFinanceiro.nota(id), queryFn: () => financeiro.nota(id), enabled: id > 0 });
}

/** Qualquer gravação mexe em saldos, listas e no painel: depois dela, tudo do módulo recarrega. */
export function useAcaoFinanceiro<A, R>(fn: (a: A) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesFinanceiro.tudo }) });
}
