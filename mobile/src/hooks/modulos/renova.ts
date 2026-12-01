/** Hooks do módulo Vini Renova (TanStack Query sobre src/services/modulos/renova.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type EnvioRenova, type FiltroGestao, type FiltroRenova, type FiltroSap, renova } from '@/services/modulos/renova';

const proxima = (ultima: { tem_mais: boolean; pagina: number }) => (ultima.tem_mais ? ultima.pagina + 1 : undefined);

export const chavesRenova = {
  tudo: ['m', 'renova'] as const,
  inicio: (f: FiltroRenova) => ['m', 'renova', 'inicio', f] as const,
  detalhe: (id: number) => ['m', 'renova', 'detalhe', id] as const,
  gestao: (f: FiltroGestao) => ['m', 'renova', 'gestao', f] as const,
  sap: (f: FiltroSap) => ['m', 'renova', 'sap', f] as const,
};

export function useInicioRenova(f: FiltroRenova) {
  return useInfiniteQuery({
    queryKey: chavesRenova.inicio(f),
    queryFn: ({ pageParam }) => renova.inicio(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useRenova(id: number) {
  // As fotos vêm por link assinado (5 min): recarrega antes de vencer.
  return useQuery({ queryKey: chavesRenova.detalhe(id), queryFn: () => renova.detalhe(id), enabled: id > 0, staleTime: 3 * 60_000, refetchInterval: 4 * 60_000 });
}

/** Decisão, chegada, venda e chamado mudam lista, números e detalhe juntos: recarrega o módulo. */
function useRecarregar() {
  const cliente = useQueryClient();
  return () => cliente.invalidateQueries({ queryKey: chavesRenova.tudo });
}

export function useAprovacao(id: number) {
  const recarregar = useRecarregar();
  return useMutation({
    mutationFn: ({ decisao, observacao }: { decisao: 'aprovar' | 'reprovar'; observacao: string }) => renova.aprovacao(id, decisao, observacao),
    onSuccess: () => void recarregar(),
  });
}

export function useRecebimento(id: number) {
  const recarregar = useRecarregar();
  return useMutation({
    mutationFn: ({ situacao, observacao }: { situacao: string; observacao: string }) => renova.recebimento(id, situacao, observacao),
    onSuccess: () => void recarregar(),
  });
}

export function useAbrirChamadoRenova(id: number) {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: () => renova.abrirChamado(id), onSuccess: () => void recarregar() });
}

export function useVendaRenova(id: number) {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: (numero: string) => renova.venda(id, numero), onSuccess: () => void recarregar() });
}

export function useExcluirRenova(id: number) {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: (confirmacao: string) => renova.excluir(id, confirmacao), onSuccess: () => void recarregar() });
}

export function useFormularioRenova() {
  return useQuery({ queryKey: ['m', 'renova', 'formulario'], queryFn: renova.formulario, staleTime: 10 * 60_000 });
}

export function usePreviaRenova() {
  return useMutation({ mutationFn: renova.previa });
}

export function useEnviarRenova() {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: (e: EnvioRenova) => renova.enviar(e), onSuccess: () => void recarregar() });
}

export function useTabelaRenova() {
  return useQuery({ queryKey: ['m', 'renova', 'tabela'], queryFn: renova.tabela, staleTime: 10 * 60_000 });
}

export function usePassoAPasso() {
  return useQuery({ queryKey: ['m', 'renova', 'passo'], queryFn: renova.passoAPasso, staleTime: 30 * 60_000 });
}

export function useGestaoRenova(f: FiltroGestao) {
  return useInfiniteQuery({
    queryKey: chavesRenova.gestao(f),
    queryFn: ({ pageParam }) => renova.gestao(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
    staleTime: 4 * 60_000, // o link da planilha vale 5 min
  });
}

export function useVisaoSap(f: FiltroSap) {
  return useInfiniteQuery({
    queryKey: chavesRenova.sap(f),
    queryFn: ({ pageParam }) => renova.sap(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useMarcarSap() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...corpo }: { id: number; acao: 'ligar' | 'dispensar' | 'reabrir'; chamado?: string; observacao?: string }) => renova.marcarSap(id, corpo),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'renova', 'sap'] }),
  });
}
