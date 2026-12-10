/**
 * As partes da escala no Ponto (09–10/12/2026): grupos de escala por loja, pedidos ao DP, irregularidades (painel
 * do DP) e sinalizações, horário das lojas e acessos (só o SUPERADMIN). A grade da semana fica em ponto.ts.
 * Cada parte segue a regra única de acesso da web; nada daqui fala com a Sólides.
 */
import { api } from '../api';
import type { Pessoa } from '../tipos';

const BASE = '/m/ponto/escala';

export type Resposta = { ok: boolean; mensagem: string };

export type DiaCurto = { dia: string; folga: boolean; texto: string; inicio?: string; fim?: string; horas?: number };

export type GrupoEscala = {
  id: number;
  nome: string;
  descricao: string | null;
  cor: string;
  inativo: boolean;
  loja: string | null;
  loja_id: number | null;
  horas_semana: number;
  resumo: string;
  dias: DiaCurto[];
  /** Revezamento (até 4 semanas): uma linha por semana com a carga. Vazio = grupo de uma semana. */
  semanas: { n: number; horas: number; dias: DiaCurto[] }[];
  pessoas: { id: number; nome: string; mudou_de_loja: boolean }[];
  n_mudou: number;
  na_solides: boolean;
  passos: { rotulo: string; ok: boolean }[];
  pronto: number;
  pode_editar: boolean;
  url_web: string;
};

export type GruposEscala = {
  grupos: GrupoEscala[];
  placar: { grupos: number; pessoas: number; cargas: number[]; mudou: number };
  equipe: { total: number; em_grupo: number; n_faltam: number; faltam: string[]; pct: number } | null;
  loja: string;
  lojas: { id: number; nome: string }[];
  na_rede: boolean;
  pode_criar: boolean;
  lojas_copiar: { id: number; nome: string }[];
  gravacao_ligada: boolean;
  url_novo: string;
};

export type PedidoDP = {
  id: number;
  colaborador: Pessoa;
  semana_inicio: string;
  grupo: string | null;
  diferencas: { dia: string; modelo: string; escala: string }[];
  status: 'PENDENTE' | 'FEITO' | 'CANCELADO';
  status_nome: string;
  solicitante: string | null;
  atendido_por: string | null;
  atendido_em: string | null;
  observacao: string | null;
  atualizado_em: string;
  pode_tratar: boolean;
};

export type PedidosDP = {
  status: string;
  status_opcoes: { valor: string; rotulo: string; n: number }[];
  pode_tratar: boolean;
  pedidos: PedidoDP[];
};

export type LojaIrregular = {
  id: number;
  nome: string;
  pessoas: number;
  total: number;
  resumo: Record<string, number>;
  alertas: { tipo: string; nivel: string; texto: string; data: string | null }[];
  sinalizacoes: { id: number; texto: string; por: string | null; em: string; corrigida_em: string | null; corrigida_por: string | null }[];
  aberta: boolean;
  pode_sinalizar: boolean;
  sugestao: string;
};

export type Irregularidades = {
  semana_inicio: string;
  semana_fim: string;
  anterior: string;
  proxima: string;
  resumo: Record<string, number>;
  tipos: Record<string, string>;
  lojas: LojaIrregular[];
  lojas_com_alerta: number;
};

export type DiaLoja = { i: number; nome: string; fechada: boolean; abre: string | null; fecha: string | null };
export type HorarioDaLoja = { id: number; nome: string; tipo: 'RUA' | 'SHOPPING' | null; tipo_nome: string | null; dias: DiaLoja[]; configurada: boolean; pode_editar: boolean };
export type HorariosLojas = { lojas: HorarioDaLoja[]; configuradas: number; tipos: { valor: string; rotulo: string }[] };

export type LiberacaoEscala = {
  user: Pessoa;
  ativo: boolean;
  permissoes: string[];
  rotulos: string[];
  alcance: 'LOJAS' | 'REDE';
  lojas: { id: number; nome: string }[];
  observacao: string | null;
  concedido_por: string | null;
  atualizado_em: string;
};

export type AcessosEscala = {
  areas: { valor: string; rotulo: string }[];
  acoes: { valor: string; rotulo: string }[];
  liberacoes: LiberacaoEscala[];
  automaticos: {
    gerentes: { nome: string; lojas: string }[];
    coordenadores: { carteira: string; nome: string | null; lojas: string }[];
    gestores_globais: string[];
    setor_dp: string | null;
    pessoas_dp: string[];
    superadmins: string[];
  };
  horas_padrao: number;
  lojas: { id: number; nome: string }[];
  pessoas: { id: number; nome: string; detalhe: string | null }[];
};

export type SalvarAcesso =
  | { acao: 'salvar'; user: number; permissoes: string[]; alcance: 'LOJAS' | 'REDE'; lojas: number[]; observacao: string }
  | { acao: 'remover'; user: number }
  | { acao: 'padrao'; horas_padrao: number };

export const pontoEscala = {
  async grupos(loja: string) {
    const { data } = await api.get<GruposEscala>(`${BASE}/grupos/`, { params: loja ? { loja } : undefined });
    return data;
  },
  async copiarGrupo(id: number, lojas: number[]) {
    const { data } = await api.post<Resposta>(`${BASE}/grupos/${id}/copiar/`, { lojas });
    return data;
  },
  async pedidos(status: string) {
    const { data } = await api.get<PedidosDP>(`${BASE}/pedidos/`, { params: status ? { status } : undefined });
    return data;
  },
  async tratarPedido(pedido: number, acao: 'feito' | 'reabrir', observacao = '') {
    const { data } = await api.post<Resposta>(`${BASE}/pedidos/`, { pedido, acao, observacao });
    return data;
  },
  async irregularidades(inicio: string) {
    const { data } = await api.get<Irregularidades>(`${BASE}/irregularidades/`, { params: inicio ? { inicio } : undefined, timeout: 120000 });
    return data;
  },
  async sinalizar(inicio: string, setor: number, texto: string) {
    const { data } = await api.post<Resposta>(`${BASE}/irregularidades/`, { inicio, setor, texto });
    return data;
  },
  async corrigida(id: number) {
    const { data } = await api.post<Resposta>(`${BASE}/sinalizacoes/${id}/corrigida/`);
    return data;
  },
  async lojas() {
    const { data } = await api.get<HorariosLojas>(`${BASE}/lojas/`);
    return data;
  },
  async salvarLoja(id: number, tipo: string, dias: { i: number; fechada: boolean; abre: string; fecha: string }[]) {
    const { data } = await api.post<Resposta>(`${BASE}/lojas/${id}/`, { tipo, dias });
    return data;
  },
  async acessos() {
    const { data } = await api.get<AcessosEscala>(`${BASE}/acessos/`);
    return data;
  },
  async salvarAcesso(corpo: SalvarAcesso) {
    const { data } = await api.post<Resposta>(`${BASE}/acessos/`, corpo);
    return data;
  },
};
