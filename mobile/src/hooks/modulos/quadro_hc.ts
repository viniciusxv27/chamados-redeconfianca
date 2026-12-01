/** Hooks do módulo Quadro de HC (TanStack Query sobre src/services/modulos/quadro_hc.ts). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type AcaoAcesso, type FiltroQuadro, type NovaMeta, type NovaMovimentacao, type NovoAjuste, quadroHC, type SalvarCarteira } from '@/services/modulos/quadro_hc';

export const chavesQuadroHC = {
  tudo: ['m', 'quadro_hc'] as const,
  quadro: (f: FiltroQuadro) => ['m', 'quadro_hc', 'quadro', f] as const,
  opcoes: ['m', 'quadro_hc', 'opcoes'] as const,
  loja: (id: number, f: FiltroQuadro) => ['m', 'quadro_hc', 'loja', id, f] as const,
  pessoa: (id: number) => ['m', 'quadro_hc', 'pessoa', id] as const,
  movimentacoes: ['m', 'quadro_hc', 'movimentacoes'] as const,
  opcoesMovimentacao: ['m', 'quadro_hc', 'opcoes_movimentacao'] as const,
  carteiras: ['m', 'quadro_hc', 'carteiras'] as const,
  acessos: ['m', 'quadro_hc', 'acessos'] as const,
};

export function useQuadroHC(filtro: FiltroQuadro) {
  // Troca de filtro mantém a árvore anterior na tela até a nova chegar (sem piscar o esqueleto).
  return useQuery({ queryKey: chavesQuadroHC.quadro(filtro), queryFn: () => quadroHC.quadro(filtro), placeholderData: keepPreviousData });
}

export function useOpcoesQuadroHC() {
  return useQuery({ queryKey: chavesQuadroHC.opcoes, queryFn: quadroHC.opcoes, staleTime: 10 * 60_000 });
}

export function useLojaHC(id: number, filtro: FiltroQuadro) {
  return useQuery({ queryKey: chavesQuadroHC.loja(id, filtro), queryFn: () => quadroHC.loja(id, filtro), enabled: id > 0, placeholderData: keepPreviousData });
}

export function usePessoaHC(id: number) {
  return useQuery({ queryKey: chavesQuadroHC.pessoa(id), queryFn: () => quadroHC.pessoa(id), enabled: id > 0 });
}

/** Ajuste manual muda a conta de mais de uma loja: recarrega o quadro todo. */
export function useSalvarAjuste() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (ajuste: NovoAjuste) => quadroHC.salvarAjuste(ajuste),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesQuadroHC.tudo }),
  });
}

export function useSalvarPrevisto(loja: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (quantidades: Record<string, number>) => quadroHC.salvarPrevisto(loja, quantidades),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesQuadroHC.tudo }),
  });
}

// ── Ações ────────────────────────────────────────────────────────────────

export function useMovimentacoesHC() {
  return useQuery({ queryKey: chavesQuadroHC.movimentacoes, queryFn: quadroHC.movimentacoes });
}

export function useOpcoesMovimentacao() {
  return useQuery({ queryKey: chavesQuadroHC.opcoesMovimentacao, queryFn: quadroHC.opcoesMovimentacao, staleTime: 2 * 60_000 });
}

export function useSimular() {
  return useMutation({ mutationFn: (m: NovaMovimentacao) => quadroHC.simular(m) });
}

/** Tudo que grava no quadro muda contas de lojas, pessoas e histórico: recarrega o módulo inteiro. */
function useGravar<A, R>(fn: (a: A) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesQuadroHC.tudo }) });
}

export function useMovimentar() {
  return useGravar((m: NovaMovimentacao) => quadroHC.movimentar(m));
}

export function useAplicarMovimentacao() {
  return useGravar((id: number) => quadroHC.aplicarMovimentacao(id));
}

export function useCancelarMovimentacao() {
  return useGravar((id: number) => quadroHC.cancelarMovimentacao(id));
}

export function useSalvarObservacao() {
  return useGravar(({ colaborador, texto }: { colaborador: number; texto: string }) => quadroHC.salvarObservacao(colaborador, texto));
}

export function useAbrirVaga() {
  return useGravar(({ setor, cargo, observacao }: { setor: number; cargo: string; observacao: string }) => quadroHC.abrirVaga(setor, cargo, observacao));
}

export function useFecharVaga() {
  return useGravar((id: number) => quadroHC.fecharVaga(id));
}

export function useSalvarMeta() {
  return useGravar((meta: NovaMeta) => quadroHC.salvarMeta(meta));
}

export function useSalvarMetaDoMes() {
  return useGravar(({ setor, colaborador, pilar, meta, competencia }: { setor: number; colaborador: number; pilar: string; meta: string; competencia: string }) =>
    quadroHC.salvarMetaDoMes(setor, colaborador, pilar, meta, competencia),
  );
}

export function useCarteirasHC() {
  return useQuery({ queryKey: chavesQuadroHC.carteiras, queryFn: quadroHC.carteiras });
}

export function useSalvarCarteira() {
  return useGravar((c: SalvarCarteira) => quadroHC.salvarCarteira(c));
}

export function useExcluirCarteira() {
  return useGravar((id: number) => quadroHC.excluirCarteira(id));
}

export function useAcessosHC() {
  return useQuery({ queryKey: chavesQuadroHC.acessos, queryFn: quadroHC.acessos });
}

export function useMudarAcesso() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (a: AcaoAcesso) => quadroHC.mudarAcesso(a),
    onSuccess: (dados) => cliente.setQueryData(chavesQuadroHC.acessos, { papeis: dados.papeis, acessos: dados.acessos, usuarios: dados.usuarios }),
  });
}
