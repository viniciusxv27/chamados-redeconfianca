/** Hooks do módulo Ponto (TanStack Query sobre src/services/modulos/ponto.ts). */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  type AcaoSolicitacao,
  type CamposAjuste,
  type CamposSolicitacao,
  type ConfigFaltas,
  type CorpoBater,
  type DiaParaSalvar,
  type EnviarFaltas,
  type FiltroCaixa,
  type FiltroSolicitacoes,
  type FiltrosRelatorio,
  ponto,
  pontoGestao,
  type Solicitacao,
} from '@/services/modulos/ponto';

export const chavesPonto = {
  tudo: ['m', 'ponto'] as const,
  resumo: ['m', 'ponto', 'resumo'] as const,
  marcacoes: ['m', 'ponto', 'marcacoes'] as const,
  ferias: ['m', 'ponto', 'ferias'] as const,
  escala: (inicio: string) => ['m', 'ponto', 'escala', inicio] as const,
  formulario: ['m', 'ponto', 'formulario'] as const,
  registrado: (dia: string) => ['m', 'ponto', 'registrado', dia] as const,
  solicitacoes: (filtro: FiltroSolicitacoes) => ['m', 'ponto', 'solicitacoes', filtro] as const,
  solicitacao: (id: number) => ['m', 'ponto', 'solicitacao', id] as const,
  caixa: (filtro: FiltroCaixa, busca: string) => ['m', 'ponto', 'caixa', filtro, busca] as const,
  bater: ['m', 'ponto', 'bater'] as const,
  jornada: ['m', 'ponto', 'jornada'] as const,
  ajustes: ['m', 'ponto', 'ajustes'] as const,
  painelAjustes: ['m', 'ponto', 'ajustes', 'painel'] as const,
  batidasDoDia: (usuario: number, dia: string) => ['m', 'ponto', 'ajustes', 'dia', usuario, dia] as const,
  equipe: (dia: string, setor: string) => ['m', 'ponto', 'equipe', dia, setor] as const,
  folhaMes: (ano: number, mes: number, usuario: number | null) => ['m', 'ponto', 'folha-mes', ano, mes, usuario] as const,
  relatorio: (f: FiltrosRelatorio) => ['m', 'ponto', 'relatorio', f] as const,
  faltas: (semana: string) => ['m', 'ponto', 'faltas', semana] as const,
  assiduidade: (meses: number, setor: number | null) => ['m', 'ponto', 'assiduidade', meses, setor] as const,
  feriasEquipe: (setor: string) => ['m', 'ponto', 'ferias-equipe', setor] as const,
  escalaEquipe: (inicio: string, setor: string) => ['m', 'ponto', 'escala-equipe', inicio, setor] as const,
};

export function useResumoPonto() {
  return useQuery({ queryKey: chavesPonto.resumo, queryFn: ponto.resumo });
}

/** Marcações vêm do Tangerino (o portal guarda 2 min em cache): não precisa refazer a cada foco. */
export function useMarcacoes(ativo = true) {
  return useQuery({ queryKey: chavesPonto.marcacoes, queryFn: ponto.marcacoes, enabled: ativo, staleTime: 60_000 });
}

export function useFerias() {
  return useQuery({ queryKey: chavesPonto.ferias, queryFn: ponto.ferias, staleTime: 5 * 60_000 });
}

export function useEscala(inicio: string) {
  return useQuery({ queryKey: chavesPonto.escala(inicio), queryFn: () => ponto.escala(inicio || undefined) });
}

export function useFormularioPonto() {
  return useQuery({ queryKey: chavesPonto.formulario, queryFn: ponto.formulario, staleTime: 30 * 60_000 });
}

/** O que o relógio registrou no dia escolhido (para conferir antes de pedir o ajuste). */
export function useRegistradoNoDia(dia: string | null) {
  return useQuery({
    queryKey: chavesPonto.registrado(dia ?? ''),
    queryFn: () => ponto.registradoNoDia(dia ?? ''),
    enabled: !!dia,
    staleTime: 5 * 60_000,
  });
}

export function useSolicitacoes(filtro: FiltroSolicitacoes) {
  return useInfiniteQuery({
    queryKey: chavesPonto.solicitacoes(filtro),
    queryFn: ({ pageParam }) => ponto.solicitacoes(filtro, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

export function useSolicitacao(id: number) {
  return useQuery({ queryKey: chavesPonto.solicitacao(id), queryFn: () => ponto.solicitacao(id), enabled: id > 0 });
}

export function useCaixaDP(filtro: FiltroCaixa, busca: string) {
  return useInfiniteQuery({
    queryKey: chavesPonto.caixa(filtro, busca),
    queryFn: ({ pageParam }) => ponto.caixa(filtro, busca, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
  });
}

/** Depois de qualquer escrita: a solicitação nova/alterada vai para o detalhe e as listas recarregam. */
function useAoGravar() {
  const cliente = useQueryClient();
  return (sol: Solicitacao) => {
    cliente.setQueryData(chavesPonto.solicitacao(sol.id), sol);
    void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'solicitacoes'] });
    void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'caixa'] });
    void cliente.invalidateQueries({ queryKey: chavesPonto.resumo });
  };
}

export function useEnviarSolicitacao() {
  const aoGravar = useAoGravar();
  return useMutation({ mutationFn: (campos: CamposSolicitacao) => ponto.enviar(campos), onSuccess: aoGravar });
}

export function useCorrigirSolicitacao(id: number) {
  const aoGravar = useAoGravar();
  return useMutation({ mutationFn: (campos: CamposSolicitacao) => ponto.corrigir(id, campos), onSuccess: aoGravar });
}

export function useAcaoSolicitacao(id: number) {
  const aoGravar = useAoGravar();
  return useMutation({ mutationFn: (acao: AcaoSolicitacao) => ponto.acao(id, acao), onSuccess: aoGravar });
}

export function useCancelarAjusteSolides() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => ponto.cancelarAjusteSolides(id),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesPonto.marcacoes }),
  });
}


// ── Bater ponto ──────────────────────────────────────────────────────────────

/** Estado do botão (interruptor do RH, Sólides no ar, status do dia). Fresco: muda a cada batida. */
export function useEstadoBater(ativo = true) {
  return useQuery({ queryKey: chavesPonto.bater, queryFn: pontoGestao.bater, enabled: ativo, staleTime: 0 });
}

/** Depois de qualquer batida: tudo que mostra o dia recarrega (e o bloqueio de jornada também). */
function useAoBater() {
  const cliente = useQueryClient();
  return () => {
    void cliente.invalidateQueries({ queryKey: chavesPonto.bater });
    void cliente.invalidateQueries({ queryKey: chavesPonto.marcacoes });
    void cliente.invalidateQueries({ queryKey: chavesPonto.jornada });
    void cliente.invalidateQueries({ queryKey: chavesPonto.resumo });
  };
}

export function useBaterPonto() {
  const aoBater = useAoBater();
  return useMutation({ mutationFn: (corpo: CorpoBater) => pontoGestao.registrar(corpo), onSettled: aoBater });
}

export function useJornada() {
  return useQuery({ queryKey: chavesPonto.jornada, queryFn: () => pontoGestao.jornada(false), staleTime: 0 });
}

export function useReconferirJornada() {
  const cliente = useQueryClient();
  const aoBater = useAoBater();
  return useMutation({
    mutationFn: () => pontoGestao.jornada(true),
    onSuccess: (dados) => {
      cliente.setQueryData(chavesPonto.jornada, dados);
      aoBater();
    },
  });
}

// ── Ajuste na Sólides ────────────────────────────────────────────────────────

export function useOpcoesAjuste(ativo = true) {
  return useQuery({ queryKey: chavesPonto.ajustes, queryFn: pontoGestao.opcoesAjuste, enabled: ativo, staleTime: 60_000 });
}

export function usePainelAjustes() {
  return useQuery({ queryKey: chavesPonto.painelAjustes, queryFn: pontoGestao.painelAjustes });
}

export function useBatidasDoDia(usuario: number | null, dia: string) {
  return useQuery({
    queryKey: chavesPonto.batidasDoDia(usuario ?? 0, dia),
    queryFn: () => pontoGestao.batidasDoDia(usuario ?? 0, dia),
    enabled: !!usuario && /^\d{4}-\d{2}-\d{2}$/.test(dia),
  });
}

function useAoAjustar() {
  const cliente = useQueryClient();
  return () => {
    void cliente.invalidateQueries({ queryKey: chavesPonto.ajustes });
    void cliente.invalidateQueries({ queryKey: chavesPonto.marcacoes });
  };
}

export function usePedirAjuste() {
  const aoAjustar = useAoAjustar();
  return useMutation({ mutationFn: (campos: CamposAjuste) => pontoGestao.pedirAjuste(campos), onSettled: aoAjustar });
}

export function useDecidirAjuste() {
  const aoAjustar = useAoAjustar();
  return useMutation({
    mutationFn: ({ id, acao, resposta }: { id: number; acao: 'aprovar' | 'recusar'; resposta?: string }) => pontoGestao.decidirAjuste(id, acao, resposta),
    onSettled: aoAjustar,
  });
}

// ── Gestão ───────────────────────────────────────────────────────────────────

export function useEquipe(dia: string, setor: string) {
  return useQuery({ queryKey: chavesPonto.equipe(dia, setor), queryFn: () => pontoGestao.equipe(dia, setor), staleTime: 60_000 });
}

export function useFolhaMes(ano: number, mes: number, usuario: number | null) {
  return useQuery({ queryKey: chavesPonto.folhaMes(ano, mes, usuario), queryFn: () => pontoGestao.folhaMes(ano, mes, usuario), staleTime: 60_000 });
}

export function useRelatorioPonto(filtros: FiltrosRelatorio) {
  return useQuery({ queryKey: chavesPonto.relatorio(filtros), queryFn: () => pontoGestao.relatorio(filtros), staleTime: 2 * 60_000 });
}

export function useFaltas(semana: string) {
  return useQuery({ queryKey: chavesPonto.faltas(semana), queryFn: () => pontoGestao.faltas(semana), staleTime: 2 * 60_000 });
}

export function useAcaoFaltas() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (corpo: ConfigFaltas | EnviarFaltas) => pontoGestao.acaoFaltas(corpo),
    onSettled: () => void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'faltas'] }),
  });
}

export function useAssiduidade(meses: number, setor: number | null) {
  return useQuery({ queryKey: chavesPonto.assiduidade(meses, setor), queryFn: () => pontoGestao.assiduidade(meses, setor), staleTime: 10 * 60_000 });
}

export function useFeriasEquipe(setor: string) {
  return useQuery({ queryKey: chavesPonto.feriasEquipe(setor), queryFn: () => pontoGestao.feriasEquipe(setor), staleTime: 5 * 60_000 });
}

export function useEscalaEquipe(inicio: string, setor: string) {
  return useQuery({ queryKey: chavesPonto.escalaEquipe(inicio, setor), queryFn: () => pontoGestao.escalaEquipe(inicio, setor) });
}

export function useSalvarEscala() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ inicio, colaborador, avulsa, setor, dias }: { inicio: string; colaborador?: number; avulsa?: number; setor: string; dias: DiaParaSalvar[] }) =>
      pontoGestao.salvarEscala(inicio, avulsa ? { avulsa } : (colaborador ?? 0), setor, dias),
    onSettled: () => {
      void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'escala-equipe'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'escala-partes'] });
    },
  });
}

export function useAtrelarSemCadastro() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ id, usuario, setor }: { id: number; usuario: number; setor: string }) => pontoGestao.atrelarSemCadastro(id, usuario, setor),
    onSettled: () => void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'escala-equipe'] }),
  });
}

export function useReplicarEscala() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ inicio, setor }: { inicio: string; setor: string }) => pontoGestao.replicarEscala(inicio, setor),
    onSettled: () => void cliente.invalidateQueries({ queryKey: ['m', 'ponto', 'escala-equipe'] }),
  });
}
