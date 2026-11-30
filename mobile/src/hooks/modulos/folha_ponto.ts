/** Hooks da Folha de Ponto (TanStack Query sobre src/services/modulos/folha_ponto.ts). */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type ArquivoPdf, type FiltrosAdmin, type FolhaDetalhe, folhaPonto, type ModoImportacao } from '@/services/modulos/folha_ponto';

export const chavesFolha = {
  tudo: ['m', 'folha_ponto'] as const,
  minhas: (ano: number | null) => ['m', 'folha_ponto', 'minhas', ano] as const,
  detalhe: (id: number) => ['m', 'folha_ponto', 'detalhe', id] as const,
  admin: (f: FiltrosAdmin) => ['m', 'folha_ponto', 'admin', f] as const,
  importacao: ['m', 'folha_ponto', 'importacao'] as const,
  acessos: ['m', 'folha_ponto', 'acessos'] as const,
};

export function useMinhasFolhas(ano: number | null) {
  return useQuery({ queryKey: chavesFolha.minhas(ano), queryFn: () => folhaPonto.minhas(ano) });
}

export function useFolha(id: number) {
  return useQuery({ queryKey: chavesFolha.detalhe(id), queryFn: () => folhaPonto.detalhe(id), enabled: id > 0 });
}

function useAoMudarFolha() {
  const cliente = useQueryClient();
  return (folha?: FolhaDetalhe) => {
    if (folha) cliente.setQueryData(chavesFolha.detalhe(folha.id), folha);
    void cliente.invalidateQueries({ queryKey: ['m', 'folha_ponto', 'minhas'] });
    void cliente.invalidateQueries({ queryKey: ['m', 'folha_ponto', 'admin'] });
  };
}

export function useAssinarFolha(id: number) {
  const aoMudar = useAoMudarFolha();
  return useMutation({ mutationFn: (png: string) => folhaPonto.assinar(id, png), onSuccess: (f) => aoMudar(f) });
}

export function useAdminFolhas(f: FiltrosAdmin) {
  return useInfiniteQuery({
    queryKey: chavesFolha.admin(f),
    queryFn: ({ pageParam }) => folhaPonto.admin(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

export function usePeriodicidade(id: number) {
  const aoMudar = useAoMudarFolha();
  return useMutation({ mutationFn: (acao: 'mensal' | 'semanal' | 'auto') => folhaPonto.periodicidade(id, acao), onSuccess: (r) => aoMudar(r.folha) });
}

export function useReenviarPdf(id: number) {
  const aoMudar = useAoMudarFolha();
  return useMutation({ mutationFn: (pdf: ArquivoPdf) => folhaPonto.reenviarPdf(id, pdf), onSuccess: (r) => aoMudar(r.folha) });
}

export function useExcluirFolha() {
  const aoMudar = useAoMudarFolha();
  return useMutation({ mutationFn: (id: number) => folhaPonto.excluir(id), onSuccess: () => aoMudar() });
}

export function useImportacao() {
  return useQuery({ queryKey: chavesFolha.importacao, queryFn: folhaPonto.importacao, staleTime: 10 * 60_000 });
}

export function useImportar() {
  const aoMudar = useAoMudarFolha();
  return useMutation({
    mutationFn: ({ modo, campos }: { modo: ModoImportacao; campos: Parameters<typeof folhaPonto.importar>[1] }) => folhaPonto.importar(modo, campos),
    onSuccess: () => aoMudar(),
  });
}

export function useExcluirMes() {
  const aoMudar = useAoMudarFolha();
  return useMutation({ mutationFn: ({ mes, ano }: { mes: number; ano: number }) => folhaPonto.excluirMes(mes, ano), onSuccess: () => aoMudar() });
}

export function useAcessosFolha() {
  return useQuery({ queryKey: chavesFolha.acessos, queryFn: folhaPonto.acessos });
}

export function useMudarAcessoFolha() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ acao, userId }: { acao: 'grant' | 'revoke'; userId: number }) => folhaPonto.mudarAcesso(acao, userId),
    onSuccess: (dados) => cliente.setQueryData(chavesFolha.acessos, dados),
  });
}
