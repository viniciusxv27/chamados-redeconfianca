/** Hooks de resultado e gestão de Vendas (TanStack Query sobre src/services/modulos/vendas_gestao.ts). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type Correcao, d1, type Filtros, gestao, type ParteParametro, resultado, type SalvarAcessoVendas } from '@/services/modulos/vendas_gestao';

/** A web se atualiza sozinha a cada minuto; o app também, enquanto a tela está aberta. */
const UM_MINUTO = 60_000;

export function useMeuResultado() {
  return useQuery({ queryKey: ['m', 'vendas', 'meu-resultado'], queryFn: resultado.meu, staleTime: UM_MINUTO });
}

export function useResultado(f: Filtros) {
  return useQuery({ queryKey: ['m', 'vendas', 'resultado', f], queryFn: () => resultado.tela(f), placeholderData: keepPreviousData, refetchInterval: UM_MINUTO });
}

export function usePainel(pagina: string, f: Filtros) {
  return useQuery({ queryKey: ['m', 'vendas', 'painel', pagina, f], queryFn: () => resultado.painel(pagina, f), placeholderData: keepPreviousData, refetchInterval: UM_MINUTO });
}

export function useParciais(pagina: string, f: Filtros) {
  return useQuery({ queryKey: ['m', 'vendas', 'parciais', pagina, f], queryFn: () => resultado.parciais(pagina, f), placeholderData: keepPreviousData, refetchInterval: UM_MINUTO });
}

// ── D-1 ──

export function useOpcoesD1() {
  return useQuery({ queryKey: ['m', 'vendas', 'd1', 'opcoes'], queryFn: d1.opcoes, staleTime: 10 * UM_MINUTO });
}

export function useDiasD1(mes: string) {
  return useQuery({ queryKey: ['m', 'vendas', 'd1', 'dias', mes], queryFn: () => d1.dias(mes), placeholderData: keepPreviousData });
}

/** A lista da esteira: um dia, as contestações abertas ou a busca por venda, CPF/CNPJ ou linha. */
export function useVendasD1(modo: 'dia' | 'contestacoes' | 'busca', valor: string) {
  return useQuery({
    queryKey: ['m', 'vendas', 'd1', 'lista', modo, valor],
    queryFn: () => (modo === 'dia' ? d1.vendas(valor) : modo === 'busca' ? d1.busca(valor) : d1.contestacoes()),
    enabled: modo === 'contestacoes' || !!valor,
  });
}

export function useVendaD1(id: number) {
  return useQuery({ queryKey: ['m', 'vendas', 'd1', 'venda', id], queryFn: () => d1.venda(id), enabled: id > 0 });
}

function useRecarregarVendas() {
  const cliente = useQueryClient();
  return () => cliente.invalidateQueries({ queryKey: ['m', 'vendas'], predicate: (q) => q.queryKey[2] !== 'lancar' && q.queryKey[3] !== 'opcoes' });
}

export function useAcaoD1(id: number) {
  const recarregar = useRecarregarVendas();
  return useMutation({
    mutationFn: (
      a:
        | { acao: 'verificar'; status: 'CONFORME' | 'DIVERGENTE'; correcoes: Correcao[]; observacao: string }
        | { acao: 'reabrir'; motivo: string }
        | { acao: 'decidir'; contestacao: number; procedente: boolean; resposta: string },
    ) =>
      a.acao === 'verificar'
        ? d1.verificar(id, { status: a.status, correcoes: a.correcoes, observacao: a.observacao })
        : a.acao === 'reabrir'
          ? d1.reabrir(id, a.motivo)
          : d1.decidir(a.contestacao, a.procedente, a.resposta),
    onSuccess: () => void recarregar(),
  });
}

export function useMinhasD1(venda?: string) {
  return useQuery({ queryKey: ['m', 'vendas', 'd1', 'minhas', venda ?? ''], queryFn: () => d1.minhas(venda) });
}

export function useContestarD1() {
  const recarregar = useRecarregarVendas();
  return useMutation({ mutationFn: (c: { verificacao: number; texto: string }) => d1.contestar(c.verificacao, c.texto), onSuccess: () => void recarregar() });
}

// ── Gestão ──

export function useFiltrosVendas(ligado = true) {
  return useQuery({ queryKey: ['m', 'vendas', 'filtros'], queryFn: gestao.filtros, staleTime: 10 * UM_MINUTO, enabled: ligado });
}

export function useAcessosVendas() {
  return useQuery({ queryKey: ['m', 'vendas', 'acessos'], queryFn: gestao.acessos });
}

export function useSalvarAcessoVendas() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (c: SalvarAcessoVendas) => gestao.salvarAcesso(c),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'vendas', 'acessos'] }),
  });
}

export function useParametros() {
  return useQuery({ queryKey: ['m', 'vendas', 'parametros'], queryFn: gestao.parametros });
}

export function useSalvarParametro() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (p: { parte: ParteParametro; corpo: object }) => gestao.salvarParametro(p.parte, p.corpo),
    onSuccess: () => {
      // O formulário de venda nova traz os planos e o Vivo+ daqui.
      for (const chave of ['parametros', 'planos-fora', 'lancar']) void cliente.invalidateQueries({ queryKey: ['m', 'vendas', chave] });
    },
  });
}

export function usePlanosForaParametros(q: string) {
  return useQuery({ queryKey: ['m', 'vendas', 'planos-fora', q], queryFn: () => gestao.planosFora(q), enabled: q.length >= 2, placeholderData: keepPreviousData });
}

export function useFormularioEdicao(id: number) {
  // A versão da venda vale só para esta abertura: nunca reaproveita um formulário antigo.
  return useQuery({ queryKey: ['m', 'vendas', 'editar', id], queryFn: () => gestao.formulario(id), enabled: id > 0, staleTime: Infinity, gcTime: 0, refetchOnMount: 'always' });
}

export function useEditarVenda(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (campos: Record<string, string | number | boolean>) => gestao.editar(id, campos),
    onSuccess: (r) => r.ok && void cliente.invalidateQueries({ queryKey: ['m', 'vendas'], predicate: (q) => !['lancar', 'editar'].includes(String(q.queryKey[2])) }),
  });
}

export function useExcluirVenda(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (c: { motivo: string; versao: string }) => gestao.excluir(id, c.motivo, c.versao),
    onSuccess: () => {
      void cliente.invalidateQueries({
        queryKey: ['m', 'vendas'],
        predicate: (q) => !['lancar', 'editar'].includes(String(q.queryKey[2])) && !(q.queryKey[2] === 'venda' && q.queryKey[3] === id),
      });
    },
  });
}

export function useImportarPrecos() {
  return useQuery({ queryKey: ['m', 'vendas', 'importar-precos'], queryFn: () => gestao.importarPrecos() });
}

export function useCategoriasPreco() {
  return useQuery({ queryKey: ['m', 'vendas', 'categorias-preco'], queryFn: gestao.categorias });
}

export function useRecarregarPrecos() {
  const cliente = useQueryClient();
  return () => {
    for (const chave of ['precos', 'produto', 'importar-precos', 'atualizacoes', 'resumo']) void cliente.invalidateQueries({ queryKey: ['m', 'vendas', chave] });
  };
}

export function useAtualizacoesPreco(id: number, ligado: boolean) {
  return useQuery({ queryKey: ['m', 'vendas', 'atualizacoes', id], queryFn: () => gestao.atualizacoes(id), enabled: ligado && id > 0 });
}

export function useSincronizarClientes() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: gestao.sincronizarClientes, onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'vendas', 'clientes'] }) });
}
