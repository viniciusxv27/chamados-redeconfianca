/** Hooks do Impulso (TanStack Query sobre src/services/modulos/impulso.ts). */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  type DetalheConteudo,
  type DetalheMeta,
  type EdicaoMeta,
  type FiltroKanban,
  impulso,
  impulsoConectar,
  impulsoInovar,
  impulsoMetas,
  type NovaIdeia,
  type NovaMeta,
  type RespostaAcao,
  type StatusMeta,
} from '@/services/modulos/impulso';

export const chavesImpulso = {
  tudo: ['m', 'impulso'] as const,
  resumo: ['m', 'impulso', 'resumo'] as const,
  ranking: ['m', 'impulso', 'ranking'] as const,
  kanban: (f: FiltroKanban) => ['m', 'impulso', 'kanban', f] as const,
  concluidas: (f: FiltroKanban, inicio: number) => ['m', 'impulso', 'concluidas', f, inicio] as const,
  meta: (id: number) => ['m', 'impulso', 'meta', id] as const,
  formulario: (tarefa: number | null, colaborador: number | null) => ['m', 'impulso', 'formulario', tarefa, colaborador] as const,
  edicao: (id: number) => ['m', 'impulso', 'edicao', id] as const,
  pessoas: (id: number, para: string) => ['m', 'impulso', 'pessoas', id, para] as const,
  duplicacao: (id: number) => ['m', 'impulso', 'duplicacao', id] as const,
  solicitacoes: ['m', 'impulso', 'solicitacoes'] as const,
  conectar: ['m', 'impulso', 'conectar'] as const,
  conteudo: (id: number) => ['m', 'impulso', 'conteudo', id] as const,
  conferencia: (status: string) => ['m', 'impulso', 'conferencia', status] as const,
  inovar: (f: { status?: string; tipo?: string }) => ['m', 'impulso', 'inovar', f] as const,
  pessoasIdeia: ['m', 'impulso', 'pessoas-ideia'] as const,
};

export function useResumoImpulso() {
  return useQuery({ queryKey: chavesImpulso.resumo, queryFn: impulso.resumo });
}

export function useRanking() {
  return useQuery({ queryKey: chavesImpulso.ranking, queryFn: impulso.ranking, staleTime: 3 * 60_000 });
}

export function useKanban(filtro: FiltroKanban) {
  return useQuery({ queryKey: chavesImpulso.kanban(filtro), queryFn: () => impulso.kanban(filtro), placeholderData: (anterior) => anterior });
}

/** "Mostrar mais" da coluna Concluída: começa depois dos cards que o Kanban já trouxe. */
export function useMaisConcluidas(filtro: FiltroKanban, inicio: number, ativo: boolean) {
  return useInfiniteQuery({
    queryKey: chavesImpulso.concluidas(filtro, inicio),
    queryFn: ({ pageParam }) => impulso.maisConcluidas(filtro, pageParam),
    initialPageParam: inicio,
    getNextPageParam: (ultima) => (ultima.restantes > 0 ? ultima.proximo : undefined),
    enabled: ativo,
  });
}

export function useMeta(id: number) {
  return useQuery({ queryKey: chavesImpulso.meta(id), queryFn: () => impulso.meta(id), enabled: id > 0 });
}

/** Depois de mexer numa meta, o Kanban e o resumo precisam se refazer. */
function atualizarListas(cliente: ReturnType<typeof useQueryClient>) {
  void cliente.invalidateQueries({ queryKey: ['m', 'impulso', 'kanban'] });
  void cliente.invalidateQueries({ queryKey: ['m', 'impulso', 'concluidas'] });
  void cliente.invalidateQueries({ queryKey: chavesImpulso.resumo });
}

export function useMoverMeta(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (status: StatusMeta) => impulso.mover(id, status),
    onSuccess: (r) => {
      cliente.setQueryData<DetalheMeta>(chavesImpulso.meta(id), r.meta);
      atualizarListas(cliente);
    },
  });
}

/** Marcar o passo do to-do: muda na tela na hora e confirma com o portal. */
export function useMarcarItem(metaId: number) {
  const cliente = useQueryClient();
  const trocar = (itemId: number) =>
    cliente.setQueryData<DetalheMeta>(chavesImpulso.meta(metaId), (m) => {
      if (!m) return m;
      const itens = m.itens.map((i) => (i.id === itemId ? { ...i, concluido: !i.concluido } : i));
      return { ...m, itens, feitos: itens.filter((i) => i.concluido).length };
    });
  return useMutation({
    mutationFn: (itemId: number) => impulso.marcarItem(itemId),
    onMutate: (itemId) => trocar(itemId),
    onError: (_e, itemId) => trocar(itemId),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: chavesImpulso.meta(metaId) });
      void cliente.invalidateQueries({ queryKey: ['m', 'impulso', 'kanban'] });
    },
  });
}

export function useComentarMeta(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (texto: string) => impulso.comentar(id, texto),
    onSuccess: (c) => {
      cliente.setQueryData<DetalheMeta>(chavesImpulso.meta(id), (m) => (m ? { ...m, comentarios: [...m.comentarios, c] } : m));
    },
  });
}

export function useAvaliarMeta(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (notas: { nota_qualidade: number; nota_prazo: number; comentario?: string }) => impulso.avaliar(id, notas),
    onSuccess: (r) => {
      cliente.setQueryData<DetalheMeta>(chavesImpulso.meta(id), r.meta);
      atualizarListas(cliente);
    },
  });
}

export function useResponderConvite() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ id, resposta }: { id: number; resposta: 'aceitar' | 'recusar' }) => impulso.responderConvite(id, resposta),
    onSuccess: (r) => {
      void cliente.invalidateQueries({ queryKey: chavesImpulso.meta(r.meta_id) });
      atualizarListas(cliente);
    },
  });
}

// ── Lançar meta e as ações da tela da meta ───────────────────────────────────

export function useFormularioMeta(tarefa: number | null, colaborador: number | null) {
  return useQuery({ queryKey: chavesImpulso.formulario(tarefa, colaborador), queryFn: () => impulsoMetas.formulario({ tarefa, colaborador }), staleTime: 60_000 });
}

export function useCriarMeta() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (m: NovaMeta) => impulsoMetas.criar(m),
    onSuccess: () => {
      atualizarListas(cliente);
      void cliente.invalidateQueries({ queryKey: chavesImpulso.solicitacoes });
    },
  });
}

export function useFormularioEdicao(id: number) {
  return useQuery({ queryKey: chavesImpulso.edicao(id), queryFn: () => impulsoMetas.formularioEdicao(id), enabled: id > 0, gcTime: 0 });
}

export function useEditarMeta(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (e: EdicaoMeta) => impulsoMetas.editar(id, e),
    onSuccess: (r) => aplicarDetalhe(cliente, id, r),
  });
}

/** A ação voltou com a meta pronta: troca na tela e refaz as listas. */
function aplicarDetalhe(cliente: ReturnType<typeof useQueryClient>, id: number, r: RespostaAcao) {
  if (r.meta) cliente.setQueryData<DetalheMeta>(chavesImpulso.meta(id), r.meta);
  atualizarListas(cliente);
  void cliente.invalidateQueries({ queryKey: chavesImpulso.solicitacoes });
}

/** Ação da tela da meta que devolve a meta atualizada (to-do, anexos, pessoas, decidir, entregar…). */
export function useAcaoMeta<T>(id: number, acao: (v: T) => Promise<RespostaAcao>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: acao, onSuccess: (r) => aplicarDetalhe(cliente, id, r) });
}

/** Excluir a meta ou cancelar o pedido: a meta some, as listas se refazem. */
export function useSumirMeta(id: number, acao: () => Promise<RespostaAcao>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: acao,
    onSuccess: () => {
      cliente.removeQueries({ queryKey: chavesImpulso.meta(id) });
      atualizarListas(cliente);
      void cliente.invalidateQueries({ queryKey: chavesImpulso.solicitacoes });
    },
  });
}

export function useDuplicarMeta(id: number) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: (colaborador: number) => impulsoMetas.duplicar(id, colaborador), onSuccess: () => atualizarListas(cliente) });
}

export function usePedidoDuplicacao(id: number) {
  return useQuery({ queryKey: chavesImpulso.duplicacao(id), queryFn: () => impulsoMetas.pedidoDuplicacao(id), enabled: id > 0 });
}

export function usePedirDuplicacao(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (p: { titulo: string; prazo: string; gestor: number }) => impulsoMetas.pedirDuplicacao(id, p),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: chavesImpulso.solicitacoes });
      void cliente.invalidateQueries({ queryKey: chavesImpulso.resumo });
    },
  });
}

export function usePessoasDaMeta(id: number, para: 'participantes' | 'parceiros' | 'duplicar', ativo: boolean) {
  return useQuery({ queryKey: chavesImpulso.pessoas(id, para), queryFn: () => impulsoMetas.pessoas(id, para), enabled: ativo && id > 0 });
}

export function useSolicitacoes() {
  return useQuery({ queryKey: chavesImpulso.solicitacoes, queryFn: impulsoMetas.solicitacoes });
}

export function useDecidirSolicitacao() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decisao, motivo }: { id: number; decisao: 'aprovar' | 'recusar'; motivo?: string }) => impulsoMetas.decidir(id, decisao, motivo),
    onSuccess: (r, v) => aplicarDetalhe(cliente, v.id, r),
  });
}

export function useCancelarSolicitacao() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => impulsoMetas.cancelarSolicitacao(id),
    onSuccess: (_r, id) => {
      cliente.removeQueries({ queryKey: chavesImpulso.meta(id) });
      atualizarListas(cliente);
      void cliente.invalidateQueries({ queryKey: chavesImpulso.solicitacoes });
    },
  });
}

// ── Conectar ─────────────────────────────────────────────────────────────────

export function useConectar() {
  return useQuery({ queryKey: chavesImpulso.conectar, queryFn: impulsoConectar.lista });
}

export function useConteudo(id: number) {
  return useQuery({ queryKey: chavesImpulso.conteudo(id), queryFn: () => impulsoConectar.conteudo(id), enabled: id > 0 });
}

/** Ações da entrega: voltam com o conteúdo pronto. */
export function useAcaoConteudo<T>(id: number, acao: (v: T) => Promise<{ mensagem: string; conteudo: DetalheConteudo }>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: acao,
    onSuccess: (r) => {
      cliente.setQueryData(chavesImpulso.conteudo(id), r.conteudo);
      void cliente.invalidateQueries({ queryKey: chavesImpulso.conectar });
    },
  });
}

export function useConferencia(status: string) {
  return useQuery({ queryKey: chavesImpulso.conferencia(status), queryFn: () => impulsoConectar.conferencia(status), placeholderData: (a) => a });
}

export function useDecidirConclusao() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decisao, observacao }: { id: number; decisao: 'aprovar' | 'recusar'; observacao?: string }) => impulsoConectar.decidir(id, decisao, observacao),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: ['m', 'impulso', 'conferencia'] });
      void cliente.invalidateQueries({ queryKey: chavesImpulso.conectar });
    },
  });
}

// ── Inovar ───────────────────────────────────────────────────────────────────

export function useInovar(f: { status?: string; tipo?: string }) {
  return useQuery({ queryKey: chavesImpulso.inovar(f), queryFn: () => impulsoInovar.lista(f), placeholderData: (a) => a });
}

export function usePessoasDaIdeia() {
  return useQuery({ queryKey: chavesImpulso.pessoasIdeia, queryFn: impulsoInovar.pessoas, staleTime: 5 * 60_000 });
}

export function useEnviarIdeia() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (i: NovaIdeia) => impulsoInovar.enviar(i),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: ['m', 'impulso', 'inovar'] });
      void cliente.invalidateQueries({ queryKey: chavesImpulso.resumo });
    },
  });
}

export function useDecidirIdeia() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...d }: { id: number; status: string; resposta_gestor?: string; executor?: number | null; prazo?: string }) => impulsoInovar.decidir(id, d),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: ['m', 'impulso', 'inovar'] });
      atualizarListas(cliente);
    },
  });
}
