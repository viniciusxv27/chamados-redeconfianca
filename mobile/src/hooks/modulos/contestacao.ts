/** Hooks do módulo Contestação (TanStack Query sobre src/services/modulos/contestacao.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type Arquivo, contestacao, contestacaoGestao, type Decisao, type FiltroGestao, type FiltroHistorico, type FiltroVendas } from '@/services/modulos/contestacao';

const TUDO = ['m', 'contestacao'] as const;
const proxima = (ultima: { tem_mais: boolean; pagina: number }) => (ultima.tem_mais ? ultima.pagina + 1 : undefined);

export const chavesContestacao = {
  tudo: TUDO,
  resumo: [...TUDO, 'resumo'] as const,
  vendas: (f: FiltroVendas) => [...TUDO, 'vendas', f] as const,
  venda: (id: number) => [...TUDO, 'venda', id] as const,
  carrinho: [...TUDO, 'carrinho'] as const,
  minhas: (status: string) => [...TUDO, 'minhas', status] as const,
  detalhe: (id: number) => [...TUDO, 'detalhe', id] as const,
  gestao: (f: FiltroGestao) => [...TUDO, 'gestao', f] as const,
  carrinhoGestor: [...TUDO, 'carrinho-gestor'] as const,
  dashboard: (mes: string) => [...TUDO, 'dashboard', mes] as const,
  historico: (f: FiltroHistorico) => [...TUDO, 'historico', f] as const,
};

/** Uma resposta muda base, carrinho, balanço e gestão juntos: recarrega o módulo todo. */
function useRecarregar() {
  const cliente = useQueryClient();
  return () => cliente.invalidateQueries({ queryKey: TUDO });
}

export function useResumoContestacao() {
  return useQuery({ queryKey: chavesContestacao.resumo, queryFn: contestacao.resumo });
}

export function useVendas(f: FiltroVendas) {
  return useInfiniteQuery({
    queryKey: chavesContestacao.vendas(f),
    queryFn: ({ pageParam }) => contestacao.vendas(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useVenda(id: number) {
  return useQuery({ queryKey: chavesContestacao.venda(id), queryFn: () => contestacao.venda(id), enabled: id > 0 });
}

export function useResponderSim(id: number) {
  const recarregar = useRecarregar();
  return useMutation({
    mutationFn: (c: { motivo?: string; evidencia?: Arquivo | null; substituirNao?: boolean }) => contestacao.sim(id, c),
    onSuccess: () => void recarregar(),
  });
}

export function useResponderNao(id: number) {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: (justificativa: string) => contestacao.nao(id, justificativa), onSuccess: () => void recarregar() });
}

export function useDesfazerNao(id: number) {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: () => contestacao.desfazerNao(id), onSuccess: () => void recarregar() });
}

export function useDeAcordoNoNao() {
  const recarregar = useRecarregar();
  return useMutation({
    mutationFn: (v: { id: number; acao: 'de_acordo' | 'discorda'; motivo?: string }) => contestacao.deAcordoNoNao(v.id, v.acao, v.motivo),
    onSuccess: () => void recarregar(),
  });
}

export function useManterNao() {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: (v: { id: number; resposta: string }) => contestacao.manterNao(v.id, v.resposta), onSuccess: () => void recarregar() });
}

export function useCarrinho() {
  return useQuery({ queryKey: chavesContestacao.carrinho, queryFn: contestacao.carrinho });
}

export function useRemoverDoCarrinho() {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: (id: number) => contestacao.remover(id), onSuccess: () => void recarregar() });
}

export function useLimparCarrinho() {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: contestacao.limpar, onSuccess: () => void recarregar() });
}

export function useMinhas(status: string) {
  return useQuery({ queryKey: chavesContestacao.minhas(status), queryFn: () => contestacao.minhas(status), placeholderData: keepPreviousData });
}

export function useDetalheContestacao(id: number) {
  return useQuery({ queryKey: chavesContestacao.detalhe(id), queryFn: () => contestacao.detalhe(id), enabled: id > 0 });
}

export function useDeAcordoNoParecer(id: number) {
  const recarregar = useRecarregar();
  return useMutation({
    mutationFn: (v: { acao: 'confirmar' | 'negar'; observacao: string }) => contestacao.deAcordoNoParecer(id, v.acao, v.observacao),
    onSuccess: () => void recarregar(),
  });
}

// ── Gestão ──────────────────────────────────────────────────────────────────

export function useGestao(f: FiltroGestao) {
  return useQuery({ queryKey: chavesContestacao.gestao(f), queryFn: () => contestacaoGestao.lista(f), placeholderData: keepPreviousData });
}

/** Ações da gestão numa contestação (aprovar, rejeitar, pagar…): todas recarregam o módulo. */
export function useAcaoGestao<T, R>(fn: (v: T) => Promise<R>) {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: fn, onSuccess: () => void recarregar() });
}

export function useCarrinhoGestor() {
  return useQuery({ queryKey: chavesContestacao.carrinhoGestor, queryFn: contestacaoGestao.carrinho });
}

export function useSalvarNoCarrinhoGestor() {
  const recarregar = useRecarregar();
  return useMutation({
    mutationFn: (v: { ids: number[]; decisao: Decisao; observacao?: string }) => contestacaoGestao.carrinhoSalvar(v.ids, v.decisao, v.observacao),
    onSuccess: () => void recarregar(),
  });
}

export function useDashboard(mes: string) {
  return useQuery({ queryKey: chavesContestacao.dashboard(mes), queryFn: () => contestacaoGestao.dashboard(mes), placeholderData: keepPreviousData });
}

export function useHistoricoContestacao(f: FiltroHistorico) {
  return useQuery({ queryKey: chavesContestacao.historico(f), queryFn: () => contestacaoGestao.historico(f), placeholderData: keepPreviousData });
}
