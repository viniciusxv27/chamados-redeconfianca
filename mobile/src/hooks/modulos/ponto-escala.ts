/** Hooks das partes da escala no Ponto (TanStack Query sobre src/services/modulos/ponto-escala.ts). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { pontoEscala, type DecisaoEscala, type SalvarAcesso } from '@/services/modulos/ponto-escala';

export const chavesEscala = {
  tudo: ['m', 'ponto', 'escala-partes'] as const,
  grupos: (loja: string) => ['m', 'ponto', 'escala-partes', 'grupos', loja] as const,
  aprovacao: ['m', 'ponto', 'escala-partes', 'aprovacao'] as const,
  pedidos: (status: string) => ['m', 'ponto', 'escala-partes', 'pedidos', status] as const,
  irregularidades: (inicio: string) => ['m', 'ponto', 'escala-partes', 'irregularidades', inicio] as const,
  lojas: ['m', 'ponto', 'escala-partes', 'lojas'] as const,
  acessos: ['m', 'ponto', 'escala-partes', 'acessos'] as const,
};

export const useGruposEscala = (loja: string) => useQuery({ queryKey: chavesEscala.grupos(loja), queryFn: () => pontoEscala.grupos(loja), placeholderData: (a) => a });
export const useAprovacaoEscala = () => useQuery({ queryKey: chavesEscala.aprovacao, queryFn: pontoEscala.aprovacao });
export const usePedidosDP = (status: string) => useQuery({ queryKey: chavesEscala.pedidos(status), queryFn: () => pontoEscala.pedidos(status), placeholderData: (a) => a });
export const useIrregularidades = (inicio: string) => useQuery({ queryKey: chavesEscala.irregularidades(inicio), queryFn: () => pontoEscala.irregularidades(inicio) });
export const useHorariosLojas = () => useQuery({ queryKey: chavesEscala.lojas, queryFn: pontoEscala.lojas });
export const useAcessosEscala = () => useQuery({ queryKey: chavesEscala.acessos, queryFn: pontoEscala.acessos });

function useMudar<T>(fn: (v: T) => Promise<{ ok: boolean; mensagem: string }>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: () => {
      void cliente.invalidateQueries({ queryKey: chavesEscala.tudo });
      void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'escala-equipe'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'resumo'] });
    },
  });
}

export const useCopiarGrupo = () => useMudar((v: { id: number; lojas: number[] }) => pontoEscala.copiarGrupo(v.id, v.lojas));
export const useMontarGrupos = () => useMudar((loja: string) => pontoEscala.montarGrupos(loja));
export const useLojaFechada = () => useMudar((v: { id: number; fechar: boolean }) => pontoEscala.lojaFechada(v.id, v.fechar));
export const useDecidirEscala = () => useMudar((corpo: DecisaoEscala) => pontoEscala.decidir(corpo));
export const useTratarPedido = () => useMudar((v: { pedido: number; acao: 'feito' | 'reabrir'; observacao?: string }) => pontoEscala.tratarPedido(v.pedido, v.acao, v.observacao));
export const useSinalizar = () => useMudar((v: { inicio: string; setor: number; texto: string }) => pontoEscala.sinalizar(v.inicio, v.setor, v.texto));
export const useSinalizacaoCorrigida = () => useMudar((id: number) => pontoEscala.corrigida(id));
export const useSalvarHorarioLoja = () =>
  useMudar((v: { id: number; tipo: string; dias: { i: number; fechada: boolean; abre: string; fecha: string }[] }) => pontoEscala.salvarLoja(v.id, v.tipo, v.dias));
export const useSalvarAcessoEscala = () => useMudar((corpo: SalvarAcesso) => pontoEscala.salvarAcesso(corpo));
