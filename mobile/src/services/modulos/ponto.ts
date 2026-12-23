/**
 * Módulo Ponto (/api/mobile/v1/m/ponto/): bater ponto (a mesma view do portal, com selfie e
 * localização), Meu ponto (Tangerino), ajuste de ponto na Sólides, Solicitações ao DP, férias,
 * escala, a caixa do DP e a gestão (equipe, folha do mês, relatório, faltas, assiduidade,
 * férias da equipe e a escala da loja) — cada parte com a trava da tela web.
 */
import { api } from '../api';
import type { Pagina, Pessoa } from '../tipos';

const BASE = '/m/ponto';

export type Opcao = { valor: string; rotulo: string };

export type ResumoPonto = {
  /** Travado pela jornada: só "Meu ponto" e bater ficam abertos (como na web). */
  jornada_bloqueada: boolean;
  /** O RH liga o registro pelo portal (bater e/ou retroativa). */
  registro_ligado: boolean;
  gestao: Partial<PapeisPonto>;
  secoes: { marcacoes: boolean; ferias: boolean; solicitacoes: boolean; escala: boolean; caixa_dp: boolean };
  vinculado: boolean;
  solicitacoes: { abertas: number; devolvidas: number; total: number };
  dp_pendentes: number;
};

export type Batida = { tipo: 'ENTRADA' | 'SAIDA'; hora: string; iso: string; editado: boolean };

export type DiaPonto = {
  dia: string;
  semana: string;
  eventos: Batida[];
  horas: string;
  segundos: number;
  previsto: string | null;
  previsto_segundos: number | null;
  diferenca_segundos: number | null;
  aberto: boolean;
  fim_de_semana: boolean;
  sem_marcacao: boolean;
};

export type Totais = { feito: string | null; previsto: string | null; diferenca: string | null; diferenca_segundos: number | null };

export type AjusteSolides = {
  id: number;
  tipo: string;
  tipo_nome: string;
  dia: string;
  resumo: string;
  motivo: string;
  status: 'PENDENTE' | 'APLICADA' | 'RECUSADA' | 'ERRO' | 'CANCELADA';
  status_nome: string;
  resposta: string | null;
  criado_em: string;
  pode_cancelar: boolean;
};

export type PainelPonto = {
  hoje: string;
  inicio_semana: string;
  integracao_ativa: boolean;
  vinculado: boolean;
  isento: boolean;
  erro: string | null;
  status: {
    situacao: 'SEM_ENTRADA' | 'TRABALHANDO' | 'EM_INTERVALO' | 'ENCERRADO';
    rotulo: string;
    eventos: Batida[];
    trabalhado: string;
    trabalhado_segundos: number;
    dentro: boolean;
    desde: string | null;
    marcos: { rotulo: string; feito: boolean }[];
  } | null;
  pendencias: { dia: string; entrada: string; hora: string }[];
  dias: DiaPonto[];
  semana: Totais | null;
  periodo: Totais | null;
  jornada: { nome: string; horas_semana: number; resumo: string } | null;
  tem_jornada: boolean;
  /** Vendedor não vê o próprio banco de horas (servidores antigos não mandam o campo). */
  ve_banco?: boolean;
  ajustes_solides: { ligado: boolean; pedidos: AjusteSolides[] };
};

export type TipoSolicitacao = 'AJUSTE' | 'ATESTADO' | 'DECLARACAO';
export type StatusSolicitacao = 'ENVIADA' | 'EM_ANALISE' | 'DEVOLVIDA' | 'APROVADA' | 'CANCELADA';

export type SolicitacaoResumo = {
  id: number;
  tipo: TipoSolicitacao;
  tipo_nome: string;
  titulo: string;
  status: StatusSolicitacao;
  status_nome: string;
  aberta: boolean;
  data: string;
  periodo: string;
  enviada_em: string;
  dias_esperando: number;
  ajustado_no_ponto: boolean;
  anexos: number;
  colaborador?: Pessoa;
  responsavel?: Pessoa | null;
};

export type AnexoSolicitacao = {
  id: number;
  nome: string;
  tipo: string;
  tamanho: number;
  imagem: boolean;
  pdf: boolean;
  removido: boolean;
  enviado_em: string;
  url: string;
};

export type EventoSolicitacao = {
  id: number;
  acao: 'CRIADA' | 'REENVIADA' | 'EM_ANALISE' | 'APROVADA' | 'DEVOLVIDA' | 'CANCELADA' | 'COMENTARIO' | 'AJUSTADA';
  acao_nome: string;
  autor: Pessoa | null;
  texto: string | null;
  alteracoes: { campo: string; antes: string; depois: string }[];
  em: string;
};

export type Solicitacao = SolicitacaoResumo & {
  especie: string | null;
  especie_nome: string | null;
  data_fim: string | null;
  hora_inicio: string | null;
  hora_fim: string | null;
  dias: number;
  motivo_ajuste: string | null;
  motivo_nome: string | null;
  marcacoes: { rotulo: string; hora: string }[];
  justificativa: string;
  resposta: string | null;
  ajustado_em: string | null;
  aprovada_em: string | null;
  registrado: string[] | null;
  anexos_lista: AnexoSolicitacao[];
  anexos_removidos: AnexoSolicitacao[];
  eventos: EventoSolicitacao[];
  outras: SolicitacaoResumo[];
  dono: boolean;
  dp: boolean;
  pode_corrigir: boolean;
  pode_cancelar: boolean;
  pode_analisar: boolean;
  pode_assumir: boolean;
  pode_lancar: boolean;
  pode_comentar: boolean;
  url_web: string;
  /** 09/12/2026: aprovar um ajuste já grava os horários na Sólides (o DP vê as tentativas). */
  aprovar_grava_solides?: boolean;
  ajustes_solides?: { id: number; tipo: string; resumo: string; status: string; status_nome: string; retorno: string | null }[];
  /** Só na resposta de uma ação: o que a Sólides respondeu (aprovar ajuste / "Gravar na Sólides agora"). */
  solides?: { ok: boolean; mensagem: string } | null;
};

export type Formulario = {
  tipos: Opcao[];
  especies: Record<'ATESTADO' | 'DECLARACAO', Opcao[]>;
  motivos: Opcao[];
  rotulos_marcacao: string[];
  extensoes: string[];
  tamanho_max_mb: number;
  anexos_max: number;
  dias_para_tras_ajuste: number;
  dias_atestado_max: number;
  hoje: string;
};

export type FiltroSolicitacoes = '' | 'abertas' | StatusSolicitacao;

export type ListaSolicitacoes = Pagina<SolicitacaoResumo> & {
  contagem: { abertas: number; devolvidas: number; aprovadas: number; total: number };
};

export type FiltroCaixa = 'pendentes' | 'devolvidas' | 'lancar' | 'aprovadas' | 'todas';

export type Caixa = Pagina<SolicitacaoResumo> & {
  filtro: FiltroCaixa;
  kpis: { aguardando: number; em_analise: number; devolvidas: number; lancar: number; aprovadas_mes: number; atrasadas: number };
};

export type Ferias = {
  integracao_ativa: boolean;
  vinculado: boolean;
  disponivel: boolean;
  motivo?: string | null;
  admissao?: string | null;
  saldo_total?: number;
  dias_vencidos?: number;
  em_gozo?: Lancamento | null;
  volta_em?: string | null;
  dias_restantes_gozo?: number;
  proxima?: Lancamento | null;
  programadas?: Lancamento[];
  passadas?: Lancamento[];
  periodos?: PeriodoFerias[];
  vencendo?: number;
};

export type Lancamento = { inicio: string; fim: string; dias: number; status: string };

export type PeriodoFerias = {
  numero: number;
  inicio: string;
  fim: string;
  completo: boolean;
  concessivo_fim: string;
  direito: number;
  gozados: number;
  saldo: number;
  vencido: boolean;
  vencendo: boolean;
  sem_dados: boolean;
  dias_para_vencer: number;
};

export type DiaEscala = {
  data: string;
  nome: string;
  hoje: boolean;
  tipo: 'TRABALHO' | 'FOLGA' | 'FERIADO' | null;
  entrada: string | null;
  saida_almoco: string | null;
  volta_almoco: string | null;
  saida: string | null;
  observacao: string | null;
  horas: number;
};

export type Escala = {
  semana_inicio: string;
  semana_fim: string;
  anterior: string;
  proxima: string;
  dias: DiaEscala[];
  tem_escala: boolean;
  horas: number;
  horas_meta: number;
  abaixo_da_meta: boolean;
  monta_escala: boolean;
};

export type ArquivoLocal = { uri: string; nome: string; tipo: string; tamanho?: number };

/** Campos do formulário do portal (solicitacoes_dp/servicos.py:ler): horas vão como hora_0…hora_5. */
export type CamposSolicitacao = {
  tipo: TipoSolicitacao;
  data: string;
  justificativa: string;
  motivo_ajuste?: string;
  horas?: Record<number, string>;
  especie?: string;
  data_fim?: string;
  hora_inicio?: string;
  hora_fim?: string;
  anexos?: ArquivoLocal[];
  /** Só na correção. */
  comentario?: string;
  remover?: number[];
};

export type AcaoSolicitacao =
  | { acao: 'cancelar' | 'comentar' | 'devolver'; texto?: string }
  | { acao: 'assumir' | 'lancar' | 'solides' }
  | { acao: 'aprovar'; texto?: string; arquivar?: boolean; ajustado?: boolean };

function formulario(campos: CamposSolicitacao) {
  const corpo = new FormData();
  corpo.append('tipo', campos.tipo);
  corpo.append('data', campos.data);
  corpo.append('justificativa', campos.justificativa);
  if (campos.motivo_ajuste) corpo.append('motivo_ajuste', campos.motivo_ajuste);
  for (const [i, hora] of Object.entries(campos.horas ?? {})) if (hora) corpo.append(`hora_${i}`, hora);
  if (campos.especie) corpo.append('especie', campos.especie);
  if (campos.data_fim) corpo.append('data_fim', campos.data_fim);
  if (campos.hora_inicio) corpo.append('hora_inicio', campos.hora_inicio);
  if (campos.hora_fim) corpo.append('hora_fim', campos.hora_fim);
  if (campos.comentario) corpo.append('comentario', campos.comentario);
  for (const id of campos.remover ?? []) corpo.append('remover', String(id));
  for (const a of campos.anexos ?? []) {
    // React Native aceita {uri, name, type} no FormData.
    corpo.append('anexos', { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
  }
  return corpo;
}

const multipart = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 };

export const ponto = {
  async resumo() {
    const { data } = await api.get<ResumoPonto>(`${BASE}/resumo/`);
    return data;
  },
  async marcacoes() {
    const { data } = await api.get<PainelPonto>(`${BASE}/marcacoes/`, { timeout: 45000 });
    return data;
  },
  async cancelarAjusteSolides(id: number) {
    const { data } = await api.post<AjusteSolides>(`${BASE}/ajustes-solides/${id}/cancelar/`);
    return data;
  },
  async ferias() {
    const { data } = await api.get<Ferias>(`${BASE}/ferias/`, { timeout: 45000 });
    return data;
  },
  async escala(inicio?: string) {
    const { data } = await api.get<Escala>(`${BASE}/escala/`, { params: inicio ? { inicio } : undefined });
    return data;
  },
  async formulario() {
    const { data } = await api.get<Formulario>(`${BASE}/formulario/`);
    return data;
  },
  async registradoNoDia(dia: string) {
    const { data } = await api.get<{ horas: string[] | null }>(`${BASE}/marcacoes-do-dia/`, { params: { data: dia } });
    return data.horas;
  },
  async solicitacoes(filtro: FiltroSolicitacoes, pagina: number) {
    const { data } = await api.get<ListaSolicitacoes>(`${BASE}/solicitacoes/`, { params: { status: filtro || undefined, pagina } });
    return data;
  },
  async solicitacao(id: number) {
    const { data } = await api.get<Solicitacao>(`${BASE}/solicitacoes/${id}/`);
    return data;
  },
  async enviar(campos: CamposSolicitacao) {
    const { data } = await api.post<Solicitacao>(`${BASE}/solicitacoes/`, formulario(campos), multipart);
    return data;
  },
  async corrigir(id: number, campos: CamposSolicitacao) {
    const { data } = await api.post<Solicitacao>(`${BASE}/solicitacoes/${id}/corrigir/`, formulario(campos), multipart);
    return data;
  },
  async acao(id: number, acao: AcaoSolicitacao) {
    const { data } = await api.post<Solicitacao>(`${BASE}/solicitacoes/${id}/acao/`, acao);
    return data;
  },
  async caixa(filtro: FiltroCaixa, busca: string, pagina: number) {
    const { data } = await api.get<Caixa>(`${BASE}/caixa/`, { params: { filtro, q: busca || undefined, pagina } });
    return data;
  },
};


// ── Bater ponto ──────────────────────────────────────────────────────────────

export type Justificativa = { id: number; nome: string };

export type EstadoBater = {
  integracao_ativa: boolean;
  vinculado: boolean;
  isento: boolean;
  pode_bater: boolean;
  pode_atrasado: boolean;
  registro_indisponivel: boolean;
  registro_desligado: boolean;
  url_relogio_web: string;
  exige_foto: boolean;
  almoco_minimo_minutos: number;
  disponivel: boolean;
  motivo: string | null;
  situacao: 'SEM_ENTRADA' | 'TRABALHANDO' | 'EM_INTERVALO' | 'ENCERRADO' | null;
  rotulo: string | null;
  proxima_acao: 'ENTRADA' | 'SAIDA';
  dentro: boolean;
  desde: string | null;
  trabalhado: string | null;
  trabalhado_segundos: number;
  eventos: Batida[];
  marcos: { rotulo: string; feito: boolean }[];
  pendencias: { dia: string; hora: string; entrada: string }[];
  avisos: { chave: string; titulo: string; texto: string }[];
  volta_liberada: boolean;
  falta_para_volta: number;
  justificativas: Justificativa[];
  agora: string;
};

/** O que a view do portal (tangerino.views.api_bater_ponto) devolve. */
export type RespostaBater = {
  sucesso: boolean;
  mensagem?: string;
  erro?: string;
  detalhe?: string;
  nsr?: number | string | null;
  hora?: string;
  avisos?: string[];
  situacao?: string;
  rotulo?: string;
  url_relogio_web?: string;
};

export type CorpoBater =
  | { foto?: string; latitude?: number; longitude?: number }
  | { atrasado: true; quando: string; justificativa_id: number; justificativa_texto: string; observacao?: string; foto?: string };

export type Jornada = {
  bloqueado: boolean;
  motivo: { motivo: 'SEM_ENTRADA' | 'EM_ALMOCO' | 'SAIDA_PENDENTE'; titulo: string; texto: string; minutos?: number; falta_para_o_minimo?: number } | null;
  registro?: EstadoBater;
};

// ── Ajuste na Sólides ────────────────────────────────────────────────────────

export type TipoAjusteSolides = 'ALTERAR' | 'INCLUIR' | 'EXCLUIR';

export type PedidoAjuste = AjusteSolides & {
  antigo: string | null;
  novo: string | null;
  justificativa: string | null;
  direto: boolean;
  decidido_em: string | null;
  aplicada_em: string | null;
  retorno_solides: string | null;
  pessoa?: Pessoa;
  solicitante?: Pessoa | null;
  decidido_por?: Pessoa | null;
};

export type OpcoesAjuste = {
  ligado: boolean;
  vinculado: boolean;
  responsavel: boolean;
  setor: string | null;
  tipos: Opcao[];
  justificativas: Justificativa[];
  pedidos: PedidoAjuste[];
};

export type ItemEscolha = { id: number; nome: string; detalhe?: string | null };

export type PainelAjustes = {
  setor: string | null;
  pendentes: PedidoAjuste[];
  historico: PedidoAjuste[];
  pessoas: ItemEscolha[];
  tipos: Opcao[];
  justificativas: Justificativa[];
};

/** O corpo do modal de ajuste da web (_modal_ajuste.html). Horários 'AAAA-MM-DDTHH:MM' ou ISO. */
export type CamposAjuste = {
  tipo: TipoAjusteSolides;
  dia: string;
  antigo?: string;
  novo?: string;
  motivo: string;
  justificativa_id?: number;
  justificativa_texto?: string;
  direto?: '1';
  usuario_id?: number;
};

export type RespostaAjuste = { ok: boolean; mensagem: string | null; erro: string | null; pedido: PedidoAjuste | null };

// ── Gestão ───────────────────────────────────────────────────────────────────

export type PapeisPonto = {
  equipe: boolean;
  folha_mes: boolean;
  escolhe_pessoa: boolean;
  relatorio: boolean;
  faltas: boolean;
  configura_faltas: boolean;
  assiduidade: boolean;
  ferias_equipe: boolean;
  /** Ver a grade da semana (regra única da escala, 09/12/2026); ``escala_edita`` = também edita. */
  escala_equipe: boolean;
  escala_edita?: boolean;
  escala_grupos?: boolean;
  /** Diretoria: aprova os grupos (e quantos esperam). */
  escala_aprovacao?: boolean;
  escala_para_aprovar?: number;
  escala_pedidos?: boolean;
  escala_irregularidades?: boolean;
  escala_lojas?: boolean;
  escala_acessos?: boolean;
  ajustes_responsavel: boolean;
  administracao: boolean;
};

export type OpcaoSetor = { valor: string; nome: string };

export type PessoaEquipe = {
  employee_id: number;
  nome: string;
  usuario_id: number | null;
  setor: string | null;
  situacao: 'SEM_ENTRADA' | 'TRABALHANDO' | 'EM_INTERVALO' | 'ENCERRADO' | null;
  rotulo: string | null;
  trabalhado: string | null;
  dentro: boolean;
  eventos: Batida[];
};

export type Equipe = {
  dia: string;
  hoje: string;
  erro: string | null;
  setor: string;
  setores: OpcaoSetor[];
  linhas: PessoaEquipe[];
  sem_marcacao: PessoaEquipe[];
  totais: { trabalhando?: number; em_intervalo?: number; encerrado?: number; sem_marcacao?: number };
};

export type FolhaMes = {
  ano: number;
  mes: number;
  hoje: string;
  alvo: Pessoa;
  proprio: boolean;
  e_gestor: boolean;
  integracao_ativa: boolean;
  vinculado: boolean;
  erro: string | null;
  dias: DiaPonto[];
  totais: (Totais & { total: string }) | null;
  jornada: { nome: string; horas_semana: number } | null;
  tem_jornada: boolean;
  dias_trabalhados: number;
  dias_em_aberto: number;
  pessoas: ItemEscolha[];
  futuro: boolean;
  atualizado_em?: string;
};

export type LinhaRelatorio = {
  usuario_id: number;
  nome: string;
  loja: string;
  data: string;
  semana: string;
  batidas: string[];
  extras: string[];
  previsto: string;
  trabalhado: string;
  intervalo: string;
  horas_extras: string;
  pendencias: string[];
  tem_pendencia: boolean;
};

export type FiltrosRelatorio = { de?: string; ate?: string; setor?: number | null; usuario?: number | null; pendencias?: boolean };

export type Relatorio = {
  filtros: { de: string; ate: string; encurtado: boolean; setor: number | null; usuario: number | null; pendencias: boolean };
  resumo: { dias: number; pessoas: number; com_pendencia: number; sem_batida: number; previsto: string; trabalhado: string; horas_extras: string };
  linhas: LinhaRelatorio[];
  total_linhas: number;
  limitado: boolean;
  aviso: { erro: string | null; buscou: number };
  setores: { id: number; nome: string }[];
  pessoas: ItemEscolha[];
  maximo_de_dias: number;
  excel: string;
};

export type LojaFaltas = {
  setor_id: number | null;
  nome: string;
  e_loja: boolean;
  faltas: number;
  destino: string;
  texto: string | null;
  gerentes: { nome: string; tem_telefone: boolean }[];
  pessoas: { id: number; nome: string; dias: string[] }[];
};

export type Faltas = {
  inicio: string;
  fim: string;
  semanas: { inicio: string; fim: string }[];
  faltas: number;
  pessoas: number;
  aviso: { erro: string | null };
  lojas: LojaFaltas[];
  texto_dp: string;
  pode_configurar: boolean;
  config: { ativo: boolean; dia_semana: number; dia_nome: string; hora_envio: string | null; gerentes: boolean; grupo_da_loja: boolean; orientacao: string; dp: number[] };
  dias: { valor: number; rotulo: string }[];
  dp_com_telefone: string[];
  sem_canal: boolean;
  envios: { quando: string; destino: string; para: string | null; periodo: string; faltas: number; enviado: boolean; manual: boolean; detalhe: string | null }[];
  pessoas_dp: ItemEscolha[];
};

export type ConfigFaltas = { secao: 'config'; ativo: boolean; gerentes: boolean; grupo_da_loja: boolean; dia_semana: number; hora_envio: string; orientacao: string; dp: number[] };
export type EnviarFaltas = { secao: 'enviar'; semana: string; para?: 'eu'; reenviar?: boolean };

export type Metricas = {
  absenteismo: number | null;
  marcacao_correta: number | null;
  faixa: string;
  faixa_classe: 'excelente' | 'boa' | 'regular' | 'atencao' | 'sem';
  faltas: number;
  esquecimentos: number;
  ajustes: number;
  dias_previstos: number;
  trabalhados: number;
  corretos: number;
};

export type LojaAssiduidade = { id: number | null; nome: string; pessoas: number; meses: Metricas[]; evolucao_correta: number | null; evolucao_absenteismo: number | null };

export type Assiduidade = {
  rotulos: string[];
  ref: number;
  ref_rotulo: string;
  rede: (Metricas & { rotulo: string })[];
  lojas: LojaAssiduidade[];
  pessoas: { id: number; nome: string; loja: string; ref: Metricas | null; meses: (Metricas | null)[]; evolucao_correta: number | null }[];
  destaques: { id: number; nome: string; loja: string }[];
  evolucao: LojaAssiduidade[];
  piora: LojaAssiduidade[];
  setores: { id: number; nome: string }[];
  meses: number;
  setor: number | null;
  gerado_em: string;
  faixas: { rotulo: string; limite: string }[];
};

export type FeriasEquipe = {
  erro: string | null;
  setor: string;
  setores: OpcaoSetor[];
  linhas: {
    employee_id: number;
    nome: string;
    setor: string | null;
    admissao: string | null;
    saldo_total: number;
    dias_vencidos: number;
    em_gozo: Lancamento | null;
    proxima: Lancamento | null;
    volta_em: string | null;
    vencendo: { fim: string; saldo: number; dias: number }[];
  }[];
  total_pessoas: number;
  em_gozo: number;
  vencidas: number;
  vencendo: number;
  programadas: number;
};

export type TipoDiaEscala = 'TRABALHO' | 'FOLGA' | 'FERIADO';

export type CelulaEscala = {
  data: string;
  tipo: TipoDiaEscala | null;
  entrada: string | null;
  saida_almoco: string | null;
  volta_almoco: string | null;
  saida: string | null;
  horas: number;
  /** Dia com alerta de jornada (mais de 8h24). */
  alerta?: boolean;
  /** Dia em branco: vale o horário do grupo da pessoa. */
  do_grupo?: boolean;
};

export type AlertaEscala = { tipo: string; nivel: string; texto: string; chave: string | null; data: string | null; loja_id: number | null };

/** O que toda linha da grade tem (pessoa com cadastro ou só o nome). */
export type LinhaEscalaBase = {
  horas: number;
  abaixo: boolean;
  /** Fora da carga (a menos ou, com a carga da loja, a mais). */
  fora?: boolean;
  /** A carga exata da loja na semana, em minutos (feriado desconta um dia); null = loja sem exigência. */
  carga?: { horas: number; uf: string; base: number; credito: number; feriados: string[]; total: number; meta: number; vazios: number } | null;
  horas_meta: number;
  pct: number;
  /** A pessoa pode editar esta linha (as outras só vê). */
  editavel: boolean;
  /** GG (gerente da loja) ou GO (gerente operacional). */
  papel: 'GG' | 'GO' | null;
  grupo: string | null;
  cor: string | null;
  /** A semana veio do grupo de escala (nada salvo ainda). */
  do_grupo: boolean;
  alertas: AlertaEscala[];
  celulas: CelulaEscala[];
};

export type EscalaEquipe = {
  semana_inicio: string;
  semana_fim: string;
  anterior: string;
  proxima: string;
  hoje: string;
  dias: { data: string; nome: string }[];
  horas_meta: number;
  setor: string;
  setores: { id: number; nome: string }[];
  e_global: boolean;
  pode_editar: boolean;
  so_ver_algumas: boolean;
  abaixo_da_meta: number;
  na_meta: number;
  pct_na_meta: number;
  vindas_do_grupo: number;
  alertas: AlertaEscala[];
  alertas_resumo: Record<string, number>;
  alertas_tipos: Record<string, string>;
  alertas_tem_horario: boolean;
  /** GG/GO de folga hoje: "não acionar". */
  gerencia_de_folga: { nome: string; papel: string; setor: string | null }[];
  sinalizacoes: { id: number; setor: string | null; texto: string; por: string | null; em: string; pode_corrigir: boolean }[];
  pedidos_dp_semana: number;
  linhas: (LinhaEscalaBase & { colaborador: Pessoa })[];
  /** Pessoas sem cadastro (só o nome) na semana; ``atrelar`` = usuários PADRÃO do setor dela a que dá para atrelar. */
  sem_cadastro?: (LinhaEscalaBase & { id: number; nome: string; setor: string | null; atrelar: { id: number; nome: string }[] })[];
};

export type DiaParaSalvar = { data: string; tipo: TipoDiaEscala | ''; entrada?: string; saida_almoco?: string; volta_almoco?: string; saida?: string };

const longo = { timeout: 90000 };

export const pontoGestao = {
  async bater() {
    const { data } = await api.get<EstadoBater>(`${BASE}/bater/`, { timeout: 45000 });
    return data;
  },
  /** Registra pela view do portal. Recusa da regra (400/403) vira erro; recusa da Sólides volta com sucesso=false. */
  async registrar(corpo: CorpoBater) {
    const { data } = await api.post<RespostaBater>(`${BASE}/bater/`, corpo, { timeout: 60000 });
    return data;
  },
  async jornada(reconferir = false) {
    const { data } = reconferir ? await api.post<Jornada>(`${BASE}/jornada/`, {}, { timeout: 45000 }) : await api.get<Jornada>(`${BASE}/jornada/`, { timeout: 45000 });
    return data;
  },
  async opcoesAjuste() {
    const { data } = await api.get<OpcoesAjuste>(`${BASE}/ajustes-solides/`, { timeout: 45000 });
    return data;
  },
  async pedirAjuste(campos: CamposAjuste) {
    const { data } = await api.post<RespostaAjuste>(`${BASE}/ajustes-solides/`, campos, { timeout: 60000 });
    return data;
  },
  async painelAjustes() {
    const { data } = await api.get<PainelAjustes>(`${BASE}/ajustes-solides/painel/`, { timeout: 45000 });
    return data;
  },
  async batidasDoDia(usuarioId: number, dia: string) {
    const { data } = await api.get<{ nome: string; eventos: Batida[] }>(`${BASE}/ajustes-solides/dia/`, { params: { usuario_id: usuarioId, dia }, timeout: 45000 });
    return data;
  },
  async decidirAjuste(id: number, acao: 'aprovar' | 'recusar', resposta?: string) {
    const { data } = await api.post<RespostaAjuste>(`${BASE}/ajustes-solides/${id}/decidir/`, { acao, resposta }, { timeout: 60000 });
    return data;
  },
  async papeis() {
    const { data } = await api.get<PapeisPonto>(`${BASE}/gestao/`);
    return data;
  },
  async equipe(dia: string, setor: string) {
    const { data } = await api.get<Equipe>(`${BASE}/equipe/`, { params: { dia: dia || undefined, setor: setor || undefined }, ...longo });
    return data;
  },
  async folhaMes(ano: number, mes: number, usuario?: number | null) {
    const { data } = await api.get<FolhaMes>(`${BASE}/folha-mes/`, { params: { ano, mes, usuario: usuario || undefined }, ...longo });
    return data;
  },
  async relatorio(f: FiltrosRelatorio) {
    const params = { de: f.de || undefined, ate: f.ate || undefined, setor: f.setor || undefined, usuario: f.usuario || undefined, pendencias: f.pendencias ? '1' : undefined };
    const { data } = await api.get<Relatorio>(`${BASE}/relatorio/`, { params, timeout: 180000 });
    return data;
  },
  async faltas(semana: string) {
    const { data } = await api.get<Faltas>(`${BASE}/faltas/`, { params: { semana: semana || undefined }, timeout: 180000 });
    return data;
  },
  async acaoFaltas(corpo: ConfigFaltas | EnviarFaltas) {
    const { data } = await api.post<{ ok: boolean; mensagem: string; nivel: string }>(`${BASE}/faltas/`, corpo, { timeout: 180000 });
    return data;
  },
  async assiduidade(meses: number, setor: number | null) {
    const { data } = await api.get<Assiduidade>(`${BASE}/assiduidade/`, { params: { meses, setor: setor || undefined }, timeout: 180000 });
    return data;
  },
  async feriasEquipe(setor: string) {
    const { data } = await api.get<FeriasEquipe>(`${BASE}/ferias-equipe/`, { params: { setor: setor || undefined }, ...longo });
    return data;
  },
  async escalaEquipe(inicio: string, setor: string) {
    const { data } = await api.get<EscalaEquipe>(`${BASE}/escala/equipe/`, { params: { inicio: inicio || undefined, setor: setor || undefined } });
    return data;
  },
  /** Atrela a pessoa sem cadastro a um usuário PADRÃO do setor dela: todas as semanas dela passam para o cadastro. */
  async atrelarSemCadastro(id: number, usuario: number, setor: string) {
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/escala/sem-cadastro/${id}/atrelar/`, { usuario, setor });
    return data;
  },
  /** ``quem``: o id do colaborador, ou {avulsa: id} para a pessoa sem cadastro (só o nome). */
  async salvarEscala(inicio: string, quem: number | { avulsa: number }, setor: string, dias: DiaParaSalvar[]) {
    const alvo = typeof quem === 'number' ? { colaborador: quem } : { avulsa: quem.avulsa };
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/escala/salvar/`, { inicio, ...alvo, setor, dias });
    return data;
  },
  async replicarEscala(inicio: string, setor: string) {
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/escala/replicar/`, { inicio, setor });
    return data;
  },
};
