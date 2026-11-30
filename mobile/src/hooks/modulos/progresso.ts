/** Hooks do Plano de Carreira (TanStack Query sobre src/services/modulos/progresso.ts). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type CorpoLancamentos, progresso } from '@/services/modulos/progresso';

export const chavesProgresso = {
  tudo: ['m', 'progresso'] as const,
  inicio: ['m', 'progresso', 'inicio'] as const,
  painel: ['m', 'progresso', 'painel'] as const,
  pessoa: (id: number) => ['m', 'progresso', 'pessoa', id] as const,
};

export function useJornada() {
  return useQuery({ queryKey: chavesProgresso.inicio, queryFn: progresso.inicio });
}

export function usePainelProgresso(ligado = true) {
  return useQuery({ queryKey: chavesProgresso.painel, queryFn: progresso.painel, enabled: ligado });
}

export function useJornadaPessoa(id: number) {
  return useQuery({ queryKey: chavesProgresso.pessoa(id), queryFn: () => progresso.pessoa(id), enabled: id > 0 });
}

function useMudar<T>(fn: (v: T) => Promise<{ ok: boolean; mensagem: string }>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesProgresso.tudo }) });
}

export const useLiberarProgresso = () => useMudar((liberado: boolean) => progresso.liberar(liberado));
export const useTrilhasProgresso = () => useMudar((ids: number[]) => progresso.trilhas(ids));
export const useAtualizarResultado = () => useMudar((_: void) => progresso.atualizarResultado());
export const useSalvarLancamentos = (id: number) => useMudar((corpo: CorpoLancamentos) => progresso.salvar(id, corpo));
export const useAdvertencia = (id: number) => useMudar((corpo: { data: string; motivo: string } | { apagar: number }) => progresso.advertencia(id, corpo));
export const useDecidirPedido = () =>
  useMudar((v: { pedido: number; decisao: 'PROMOVIDO' | 'NAO_AGORA'; parecer: string }) => progresso.decidir(v.pedido, v.decisao, v.parecer));
