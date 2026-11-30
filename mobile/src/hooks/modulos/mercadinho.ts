/** Hooks do módulo Mercadinho (TanStack Query sobre src/services/modulos/mercadinho.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type DadosDesconto, type DadosPremio, type FiltroVitrine, mercadinho, mercadinhoGestao, type StatusResgate } from '@/services/modulos/mercadinho';

const proxima = (ultima: { tem_mais: boolean; pagina: number }) => (ultima.tem_mais ? ultima.pagina + 1 : undefined);

export const chavesMercadinho = {
  tudo: ['m', 'mercadinho'] as const,
  vitrine: (f: FiltroVitrine) => ['m', 'mercadinho', 'vitrine', f] as const,
  premio: (id: number) => ['m', 'mercadinho', 'premio', id] as const,
  resgates: (situacao?: StatusResgate) => ['m', 'mercadinho', 'resgates', situacao ?? 'todos'] as const,
};

export function useVitrine(f: FiltroVitrine) {
  return useInfiniteQuery({
    queryKey: chavesMercadinho.vitrine(f),
    queryFn: ({ pageParam }) => mercadinho.vitrine(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function usePremio(id: number) {
  return useQuery({ queryKey: chavesMercadinho.premio(id), queryFn: () => mercadinho.premio(id), enabled: id > 0 });
}

export function useResgates(situacao?: StatusResgate) {
  return useInfiniteQuery({
    queryKey: chavesMercadinho.resgates(situacao),
    queryFn: ({ pageParam }) => mercadinho.resgates(situacao, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

/** Saldo, estoque e resgates mudam juntos: depois de resgatar/cancelar, tudo do módulo recarrega. */
function useRecarregarTudo() {
  const cliente = useQueryClient();
  return () => cliente.invalidateQueries({ queryKey: chavesMercadinho.tudo });
}

export function useResgatar(id: number) {
  const recarregar = useRecarregarTudo();
  return useMutation({ mutationFn: (respostas: string[] = []) => mercadinho.resgatar(id, respostas), onSuccess: () => void recarregar() });
}

export function useCancelarResgate() {
  const recarregar = useRecarregarTudo();
  return useMutation({ mutationFn: (id: number) => mercadinho.cancelar(id), onSuccess: () => void recarregar() });
}

export function useSugerirProduto() {
  return useMutation({ mutationFn: mercadinho.sugerir });
}

// ── Gestão ──────────────────────────────────────────────────────────────────

const G = ['m', 'mercadinho', 'gestao'] as const;

export function usePainelMercadinho() {
  return useQuery({ queryKey: [...G, 'painel'], queryFn: mercadinhoGestao.painel });
}

export function useFormularioPremio() {
  return useQuery({ queryKey: [...G, 'formulario'], queryFn: mercadinhoGestao.formulario, staleTime: 5 * 60_000 });
}

export function usePremiosGestao(f: { excluidos?: boolean; busca?: string }) {
  return useInfiniteQuery({
    queryKey: [...G, 'premios', f],
    queryFn: ({ pageParam }) => mercadinhoGestao.premios(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function usePremioGestao(id: number) {
  return useQuery({ queryKey: [...G, 'premio', id], queryFn: () => mercadinhoGestao.premio(id), enabled: id > 0 });
}

export function useResgatesGestao(f: { status?: StatusResgate; busca?: string; premio?: number }) {
  return useInfiniteQuery({
    queryKey: [...G, 'resgates', f],
    queryFn: ({ pageParam }) => mercadinhoGestao.resgates(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
    staleTime: 4 * 60_000, // o link da planilha vale 5 min
  });
}

export function useDescontos(status: string) {
  return useInfiniteQuery({
    queryKey: [...G, 'descontos', status],
    queryFn: ({ pageParam }) => mercadinhoGestao.descontos(status, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

export function useDesconto(id: number) {
  return useQuery({ queryKey: [...G, 'desconto', id], queryFn: () => mercadinhoGestao.desconto(id), enabled: id > 0 });
}

export function useSugestoesGestao(situacao: string) {
  return useInfiniteQuery({
    queryKey: [...G, 'sugestoes', situacao],
    queryFn: ({ pageParam }) => mercadinhoGestao.sugestoes(situacao, pageParam),
    initialPageParam: 1,
    getNextPageParam: proxima,
    placeholderData: keepPreviousData,
  });
}

/** Qualquer mudança na gestão mexe em estoque, saldo e vitrine: recarrega o módulo todo. */
export function useSalvarPremio(id: number | null) {
  const recarregar = useRecarregarTudo();
  return useMutation({ mutationFn: (d: DadosPremio) => mercadinhoGestao.salvarPremio(id, d), onSuccess: () => void recarregar() });
}

export function useAcaoPremio() {
  const recarregar = useRecarregarTudo();
  return useMutation({
    mutationFn: ({ id, acao }: { id: number; acao: 'status' | 'excluir' | 'restaurar' }) => mercadinhoGestao.acaoPremio(id, acao),
    onSuccess: () => void recarregar(),
  });
}

export function useMudarResgate() {
  const recarregar = useRecarregarTudo();
  return useMutation({
    mutationFn: ({ id, status, observacao }: { id: number; status: 'APROVADO' | 'ENTREGUE' | 'CANCELADO'; observacao?: string }) =>
      mercadinhoGestao.mudarResgate(id, status, observacao),
    onSuccess: () => void recarregar(),
  });
}

export function useAvisarRetirada() {
  const recarregar = useRecarregarTudo();
  return useMutation({ mutationFn: ({ id, prazo }: { id: number; prazo: string }) => mercadinhoGestao.avisarRetirada(id, prazo), onSuccess: () => void recarregar() });
}

export function useSalvarDesconto(id: number | null) {
  const recarregar = useRecarregarTudo();
  return useMutation({ mutationFn: (d: DadosDesconto) => mercadinhoGestao.salvarDesconto(id, d), onSuccess: () => void recarregar() });
}

export function useExcluirDesconto() {
  const recarregar = useRecarregarTudo();
  return useMutation({ mutationFn: (id: number) => mercadinhoGestao.excluirDesconto(id), onSuccess: () => void recarregar() });
}

export function useResponderSugestao() {
  const recarregar = useRecarregarTudo();
  return useMutation({
    mutationFn: ({ id, decisao, resposta }: { id: number; decisao: 'APROVADA' | 'RECUSADA'; resposta: string }) => mercadinhoGestao.responderSugestao(id, decisao, resposta),
    onSuccess: () => void recarregar(),
  });
}
