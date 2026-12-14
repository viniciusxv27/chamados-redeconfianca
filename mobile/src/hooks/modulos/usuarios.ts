/** Hooks do módulo Usuários (TanStack Query sobre src/services/modulos/usuarios.ts). */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type FiltrosUsuarios, gestaoUsuarios, type TipoCategoria, usuarios } from '@/services/modulos/usuarios';

export const chavesUsuarios = {
  lista: (f: FiltrosUsuarios) => ['m', 'usuarios', 'lista', f] as const,
  opcoes: ['m', 'usuarios', 'opcoes'] as const,
  detalhe: (id: number) => ['m', 'usuarios', 'detalhe', id] as const,
  ficha: (id: number) => ['m', 'usuarios', 'ficha', id] as const,
  categorias: (tipo: TipoCategoria) => ['m', 'usuarios', 'categorias', tipo] as const,
  gestao: ['m', 'usuarios', 'gestao'] as const,
  edicao: (id: number) => ['m', 'usuarios', 'edicao', id] as const,
  preCadastros: ['m', 'usuarios', 'pre-cadastro'] as const,
  grupos: ['m', 'usuarios', 'grupos'] as const,
  grupo: (id: number) => ['m', 'usuarios', 'grupo', id] as const,
};

export function useUsuarios(filtro: FiltrosUsuarios) {
  return useInfiniteQuery({
    queryKey: chavesUsuarios.lista(filtro),
    queryFn: ({ pageParam }) => usuarios.listar(filtro, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

export function useOpcoesUsuarios() {
  return useQuery({ queryKey: chavesUsuarios.opcoes, queryFn: usuarios.opcoes, staleTime: 10 * 60_000 });
}

export function useUsuario(id: number) {
  return useQuery({ queryKey: chavesUsuarios.detalhe(id), queryFn: () => usuarios.detalhe(id), enabled: id > 0 });
}

/** A ficha do nome clicável (qualquer logado; a API recorta pelo nível). */
export function useFichaColaborador(id: number) {
  return useQuery({ queryKey: chavesUsuarios.ficha(id), queryFn: () => usuarios.ficha(id), enabled: id > 0 });
}

// ── Gestão ──

export function useCapacidadesGestao() {
  return useQuery({ queryKey: chavesUsuarios.gestao, queryFn: gestaoUsuarios.capacidades, staleTime: 5 * 60_000 });
}

export function useEdicaoUsuario(id: number) {
  return useQuery({ queryKey: chavesUsuarios.edicao(id), queryFn: () => gestaoUsuarios.edicao(id), enabled: id > 0 });
}

/** Depois de mexer numa pessoa: ficha, edição e listas recarregam. */
function recarregarPessoa(cliente: ReturnType<typeof useQueryClient>, id: number) {
  void cliente.invalidateQueries({ queryKey: chavesUsuarios.edicao(id) });
  void cliente.invalidateQueries({ queryKey: chavesUsuarios.detalhe(id) });
  void cliente.invalidateQueries({ queryKey: chavesUsuarios.ficha(id) });
  void cliente.invalidateQueries({ queryKey: ['m', 'usuarios', 'lista'] });
}

export function useEditarUsuario(id: number) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: (corpo: Record<string, unknown>) => gestaoUsuarios.editar(id, corpo), onSuccess: () => recarregarPessoa(cliente, id) });
}

export function useGrupoDaPessoa(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ grupo, acao }: { grupo: number; acao: 'adicionar' | 'remover' }) => gestaoUsuarios.grupo(id, grupo, acao),
    onSuccess: () => {
      recarregarPessoa(cliente, id);
      void cliente.invalidateQueries({ queryKey: chavesUsuarios.grupos });
    },
  });
}

export function useSenhaDeOutro(id: number) {
  return useMutation({ mutationFn: ({ nova, confirmacao }: { nova: string; confirmacao: string }) => gestaoUsuarios.senha(id, nova, confirmacao) });
}

export function useFotoDeOutro(id: number) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: (arquivo: { uri: string; nome: string; tipo: string }) => gestaoUsuarios.foto(id, arquivo), onSuccess: () => recarregarPessoa(cliente, id) });
}

export function usePreCadastros() {
  return useQuery({ queryKey: chavesUsuarios.preCadastros, queryFn: gestaoUsuarios.preCadastros });
}

function recarregarPreCadastros(cliente: ReturnType<typeof useQueryClient>) {
  void cliente.invalidateQueries({ queryKey: chavesUsuarios.preCadastros });
  void cliente.invalidateQueries({ queryKey: ['m', 'usuarios', 'lista'] });
}

export function useCriarPreCadastro() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: gestaoUsuarios.criarPreCadastro, onSuccess: () => recarregarPreCadastros(cliente) });
}

export function useAnalisarPreCadastro() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (a: { id: number; aprovar: boolean; motivo?: string; documentos?: number[] }) =>
      a.aprovar ? gestaoUsuarios.aprovar(a.id) : gestaoUsuarios.reprovar(a.id, a.motivo ?? '', a.documentos ?? []),
    onSuccess: () => recarregarPreCadastros(cliente),
  });
}

export function useGruposComunicacao() {
  return useQuery({ queryKey: chavesUsuarios.grupos, queryFn: gestaoUsuarios.grupos });
}

export function useGrupoComunicacao(id: number) {
  return useQuery({ queryKey: chavesUsuarios.grupo(id), queryFn: () => gestaoUsuarios.grupoDetalhe(id), enabled: id > 0 });
}

export function useCriarGrupo() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: gestaoUsuarios.criarGrupo, onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesUsuarios.grupos }) });
}

export function useEditarGrupo(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (corpo: Record<string, unknown>) => gestaoUsuarios.editarGrupo(id, corpo),
    onSuccess: (g) => {
      cliente.setQueryData(chavesUsuarios.grupo(id), g);
      void cliente.invalidateQueries({ queryKey: chavesUsuarios.grupos });
    },
  });
}

export function useExcluirGrupo(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: () => gestaoUsuarios.excluirGrupo(id),
    onSuccess: () => {
      cliente.removeQueries({ queryKey: chavesUsuarios.grupo(id) });
      void cliente.invalidateQueries({ queryKey: chavesUsuarios.grupos });
    },
  });
}

export function useCategoriasCadastro(tipo: TipoCategoria) {
  return useQuery({ queryKey: chavesUsuarios.categorias(tipo), queryFn: () => gestaoUsuarios.categorias(tipo) });
}

/** Mudou o nome em vários cadastros: tudo o que é de usuários recarrega. */
export function useRenomearCategoria(tipo: TipoCategoria) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: (v: { chave: string; nome: string }) => gestaoUsuarios.renomearCategoria(tipo, v), onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'usuarios'] }) });
}

export function useExcluirCategoria(tipo: TipoCategoria) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (v: { chave: string; acao: 'mover' | 'limpar' | ''; destino: string }) => gestaoUsuarios.excluirCategoria(tipo, v),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'usuarios'] }),
  });
}
