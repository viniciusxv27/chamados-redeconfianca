/** Hooks do módulo Checklists (TanStack Query sobre src/services/modulos/checklists.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  type ArquivoLocal,
  checklists,
  type Execucao,
  type FiltroExecucoes,
  type FiltrosExecucoes,
  type Resposta,
  type Tarefa,
} from '@/services/modulos/checklists';

export const chavesChecklists = {
  tudo: ['m', 'checklists'] as const,
  inicio: ['m', 'checklists', 'inicio'] as const,
  lista: (filtro: FiltroExecucoes) => ['m', 'checklists', 'lista', filtro] as const,
  execucao: (id: number) => ['m', 'checklists', 'execucao', id] as const,
  acompanhamento: (dia: string) => ['m', 'checklists', 'acompanhamento', dia] as const,
  pessoa: (id: number, dia: string) => ['m', 'checklists', 'pessoa', id, dia] as const,
  gestao: ['m', 'checklists', 'gestao'] as const,
  dia: (dia: string) => ['m', 'checklists', 'dia', dia] as const,
  opcoesAtribuir: ['m', 'checklists', 'atribuir', 'opcoes'] as const,
  pessoas: (q: string) => ['m', 'checklists', 'atribuir', 'pessoas', q] as const,
  grupo: (id: number) => ['m', 'checklists', 'atribuir', 'grupo', id] as const,
  modelos: (f: object) => ['m', 'checklists', 'modelos', f] as const,
  modelo: (id: number) => ['m', 'checklists', 'modelo', id] as const,
  aprovacoes: (f: object) => ['m', 'checklists', 'aprovacoes', f] as const,
  pendentes: ['m', 'checklists', 'pendentes'] as const,
  aprovadores: ['m', 'checklists', 'aprovadores'] as const,
  execucoesAdmin: (f: object) => ['m', 'checklists', 'admin', f] as const,
  relatorio: (f: object) => ['m', 'checklists', 'relatorio', f] as const,
};

export function useInicioChecklists() {
  return useQuery({ queryKey: chavesChecklists.inicio, queryFn: checklists.inicio });
}

export function useExecucoes(filtro: FiltroExecucoes) {
  return useInfiniteQuery({
    queryKey: chavesChecklists.lista(filtro),
    queryFn: ({ pageParam }) => checklists.execucoes(filtro, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

export function useExecucao(id: number) {
  return useQuery({ queryKey: chavesChecklists.execucao(id), queryFn: () => checklists.execucao(id), enabled: id > 0 });
}

export function useAcompanhamento(dia: string) {
  return useQuery({ queryKey: chavesChecklists.acompanhamento(dia), queryFn: () => checklists.acompanhamento(dia) });
}

export function useAcompanhamentoPessoa(id: number, dia: string) {
  return useQuery({ queryKey: chavesChecklists.pessoa(id, dia), queryFn: () => checklists.acompanhamentoPessoa(id, dia), enabled: id > 0 });
}

/** Troca uma tarefa dentro do detalhe em cache (depois de subir/excluir evidência). */
function useTrocarTarefa(execucaoId: number) {
  const cliente = useQueryClient();
  return (tarefa: Tarefa) => {
    cliente.setQueryData<Execucao>(chavesChecklists.execucao(execucaoId), (atual) =>
      atual ? { ...atual, tarefas: atual.tarefas.map((t) => (t.id === tarefa.id ? tarefa : t)) } : atual,
    );
  };
}

export function useSubirEvidencias(execucaoId: number) {
  const trocar = useTrocarTarefa(execucaoId);
  return useMutation({
    mutationFn: ({ tarefaId, arquivos }: { tarefaId: number; arquivos: ArquivoLocal[] }) => checklists.subirEvidencias(tarefaId, arquivos),
    onSuccess: (r) => trocar(r.tarefa),
  });
}

export function useExcluirEvidencia(execucaoId: number) {
  const trocar = useTrocarTarefa(execucaoId);
  return useMutation({ mutationFn: (id: number) => checklists.excluirEvidencia(id), onSuccess: (r) => trocar(r.tarefa) });
}

export function useEnviarChecklist(execucaoId: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (respostas: Resposta[]) => checklists.enviar(execucaoId, respostas),
    onSuccess: (r) => {
      cliente.setQueryData(chavesChecklists.execucao(execucaoId), r.execucao);
      void cliente.invalidateQueries({ queryKey: chavesChecklists.inicio });
      void cliente.invalidateQueries({ queryKey: ['m', 'checklists', 'lista'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'checklists', 'acompanhamento'] });
    },
  });
}

// ── Gestão ───────────────────────────────────────────────────────────────

export function useGestaoChecklists() {
  return useQuery({ queryKey: chavesChecklists.gestao, queryFn: checklists.gestao });
}

export function useDiaChecklists(dia: string) {
  return useQuery({ queryKey: chavesChecklists.dia(dia), queryFn: () => checklists.dia(dia), placeholderData: keepPreviousData });
}

export function useOpcoesAtribuir() {
  return useQuery({ queryKey: chavesChecklists.opcoesAtribuir, queryFn: checklists.opcoesAtribuir });
}

export function useBuscaPessoas(q: string) {
  const termo = q.trim();
  return useQuery({ queryKey: chavesChecklists.pessoas(termo), queryFn: () => checklists.buscarPessoas(termo), enabled: termo.length >= 2 });
}

export function useMembrosDoGrupo(id: number | null) {
  return useQuery({ queryKey: chavesChecklists.grupo(id ?? 0), queryFn: () => checklists.membrosDoGrupo(id ?? 0), enabled: !!id });
}

export function useModelos(filtros: { setor?: number | null; situacao?: string; busca?: string }) {
  return useInfiniteQuery({
    queryKey: chavesChecklists.modelos(filtros),
    queryFn: ({ pageParam }) => checklists.modelos(filtros, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

export function useModelo(id: number) {
  return useQuery({ queryKey: chavesChecklists.modelo(id), queryFn: () => checklists.modelo(id), enabled: id > 0 });
}

export function useAprovacoes(filtros: { status?: string; setor?: number | null; modelo?: number | null; data?: string }) {
  return useInfiniteQuery({
    queryKey: chavesChecklists.aprovacoes(filtros),
    queryFn: ({ pageParam }) => checklists.aprovacoes(filtros, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

export function usePendentes() {
  return useQuery({ queryKey: chavesChecklists.pendentes, queryFn: checklists.pendentes });
}

export function useAprovadores() {
  return useQuery({ queryKey: chavesChecklists.aprovadores, queryFn: checklists.aprovadores });
}

export function useExecucoesAdmin(filtros: FiltrosExecucoes) {
  return useInfiniteQuery({
    queryKey: chavesChecklists.execucoesAdmin(filtros),
    queryFn: ({ pageParam }) => checklists.execucoesAdmin(filtros, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

export function useRelatorio(filtros: FiltrosExecucoes) {
  return useQuery({ queryKey: chavesChecklists.relatorio(filtros), queryFn: () => checklists.relatorio(filtros), placeholderData: keepPreviousData });
}

/** Depois de qualquer ação de gestão: tudo do módulo fica velho (listas, contadores, detalhe). */
export function useAcaoGestao<A, R>(acao: (args: A) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: acao,
    onSuccess: (r) => {
      const execucao = (r as { execucao?: Execucao } | undefined)?.execucao;
      if (execucao) cliente.setQueryData(chavesChecklists.execucao(execucao.id), execucao);
      void cliente.invalidateQueries({ queryKey: chavesChecklists.tudo });
    },
  });
}
