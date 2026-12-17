/** Hooks do módulo Contatos do ADM (TanStack Query sobre src/services/modulos/contatos.ts). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { contatos, type CamposContato, type CamposSetor, type ListaContatos } from '@/services/modulos/contatos';

export const chavesContatos = {
  tudo: ['m', 'contatos'] as const,
  lista: ['m', 'contatos', 'lista'] as const,
  pessoas: (q: string) => ['m', 'contatos', 'pessoas', q] as const,
  gestores: ['m', 'contatos', 'gestores'] as const,
};

export function useContatos() {
  return useQuery({ queryKey: chavesContatos.lista, queryFn: contatos.lista });
}

export function usePessoasCadastro(q: string) {
  const termo = q.trim();
  return useQuery({
    queryKey: chavesContatos.pessoas(termo),
    queryFn: () => contatos.pessoas(termo),
    enabled: termo.length >= 2,
    placeholderData: (anterior) => anterior,
  });
}

export function useGestoresContatos(ativo = true) {
  return useQuery({ queryKey: chavesContatos.gestores, queryFn: contatos.gestores, enabled: ativo });
}

/** Toda gravação devolve a lista nova: ela entra direto no cache (sem segunda ida ao servidor). */
function useGravar<T, R extends ListaContatos>(fn: (v: T) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (lista) => cliente.setQueryData(chavesContatos.lista, lista),
    onError: () => void cliente.invalidateQueries({ queryKey: chavesContatos.lista }),
  });
}

export const useSalvarContato = () => useGravar((c: CamposContato) => contatos.salvar(c));
export const useExcluirContato = () => useGravar((id: number) => contatos.excluir(id));
export const useOrdemContatos = () => useGravar((v: { ids: number[]; setor: number | null }) => contatos.ordem(v.ids, v.setor));
export const useSalvarSetor = () => useGravar((s: CamposSetor) => contatos.salvarSetor(s));
export const useExcluirSetor = () => useGravar((id: number) => contatos.excluirSetor(id));
export const useOrdemSetores = () => useGravar((ids: number[]) => contatos.ordemSetores(ids));

function useMudarGestores<T, R extends { gestores: unknown }>(fn: (v: T) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => cliente.setQueryData(chavesContatos.gestores, r.gestores),
    onSettled: () => void cliente.invalidateQueries({ queryKey: chavesContatos.gestores }),
  });
}

export const useIncluirGestorContatos = () => useMudarGestores((user: number) => contatos.incluirGestor(user));
export const useRemoverGestorContatos = () => useMudarGestores((id: number) => contatos.removerGestor(id));
