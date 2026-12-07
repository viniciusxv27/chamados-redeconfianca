/** Módulo Quadro de HC: o quadro de /quadro-hc/ (rede → carteira → loja → pessoas), previsto × real. */
import { api } from '../api';

export type PapelQuadro = 'SUPERADMIN' | 'GERENCIAR' | 'VER' | '';
export type SituacaoHC = 'falta' | 'sobra' | 'ok' | 'sem_previsto';
export type Rapido = 'alerta' | 'vaga' | 'novo' | 'experiencia' | 'demissao' | 'ajustado';
export type SituacaoAjuste = 'AUTO' | 'INCLUIR' | 'EXCLUIR';

export type FiltroQuadro = {
  busca?: string;
  carteira?: number | null;
  loja?: number | null;
  cargo?: string;
  rapido?: Rapido | '';
  sem_gerente?: boolean;
  hc?: 'falta' | 'sobra' | '';
};

export type NumerosHC = {
  real: number;
  previsto: number;
  falta: number;
  sobra: number;
  lojas_com_previsto: number;
  lojas_com_falta: number;
  lojas_com_sobra: number;
};

export type ComparacaoFuncao = { grupo: string; real: number; previsto: number; diferenca: number };

export type LojaResumo = {
  id: number;
  nome: string;
  adabas: string;
  e_loja: boolean;
  carteira_id: number;
  carteira: string;
  total: number;
  total_previsto: number;
  /** total − previsto (null se a loja não tem HC previsto). */
  diferenca: number | null;
  falta: number;
  sobra: number;
  situacao_hc: SituacaoHC;
  sem_gerente: boolean;
  vagas: number;
  resumo: { grupo: string; n: number }[];
  comparacao: ComparacaoFuncao[];
  marcas: { demissao: number; ajustados: number; experiencia: number; novos: number; alerta: number };
  /** Itens (pessoas e vagas) que batem com o filtro; null sem filtro. */
  encontrados: number | null;
};

export type CarteiraHC = {
  id: number;
  nome: string;
  coordenacao: string;
  total: number;
  vagas: number;
  hc: NumerosHC;
  lojas: LojaResumo[];
};

export type Quadro = {
  hoje: string;
  papel: PapelQuadro;
  pode_gerenciar: boolean;
  kpis: {
    total: number;
    lojas: number;
    vagas: number;
    vagas_previstas: number;
    sem_gerente: number;
    exp_proximas: number;
    demissao_antiga: number;
    ajustes: number;
    agendadas: number;
    para_hoje: number;
  };
  hc: NumerosHC;
  filtrando: boolean;
  resultados: number | null;
  todas_carteiras: { id: number; nome: string; total: number }[];
  carteiras: CarteiraHC[];
  sem_loja: { id: number; nome: string; cargo: string }[];
  fora: { id: number; nome: string; cargo: string; loja: string; motivo: string }[];
  /** Resumo "Metas de <mês>" (competência do mês fechada no Gerenciamento de metas); null = não há o que mostrar. */
  metas_mes?: {
    mes_nome: string;
    lojas: number;
    com_falta: { setor: number; nome: string; pilares: string[] }[];
    com_sobra: { setor: number; nome: string; pilares: string[] }[];
  } | null;
};

export type AjustePessoa = {
  funcao: string;
  setor: number | null;
  setor_nome: string;
  situacao: SituacaoAjuste;
  motivo: string;
  /** Afastado (licença, INSS…): '' = não está afastado. Só muda a aparência; a conta segue a situação. */
  afastamento?: string;
  afastamento_nome?: string;
} | null;

export type PessoaHC = {
  id: number;
  nome: string;
  iniciais: string;
  cargo: string;
  grupo: string;
  /** De onde veio a função: 'cargo' do cadastro, 'grupo' GERENTES ou ajuste 'manual'. */
  origem_funcao: 'cargo' | 'grupo' | 'manual';
  cargo_grupo: string;
  /** '' = ativo; senão o rótulo do status (Férias, Afastado…). */
  status: string;
  situacao?: string;
  ferias_inicio?: string | null;
  ferias_fim?: string | null;
  retorno?: string | null;
  login: string;
  cidade: string;
  telefone: string;
  contratacao: string | null;
  nascimento: string | null;
  exp1: string | null;
  exp2: string | null;
  exp1_alerta: '' | 'proxima' | 'passou';
  exp2_alerta: '' | 'proxima' | 'passou';
  novo: boolean;
  sai_em: string | null;
  demissao_antiga: string | null;
  observacao: string;
  agendadas: { id: number; data: string; resumo: string }[];
  ajuste: AjustePessoa;
  ajustado: boolean;
  alerta: boolean;
  experiencia: boolean;
  e_consultor: boolean;
  /** Afastado pelo ajuste manual: aparece esmaecido no quadro, a conta não muda. */
  afastado?: boolean;
  /** Quanto da meta cheia (0–100): Sem meta = 0; Proporcional = DU ÷ DU do mês. */
  meta_pct: number | null;
  meta_rotulo?: string | null;
  /** O select "Meta" da web: '100' | '80' | '60' | 'PROPORCIONAL' | 'SEM_META'. */
  meta_escolha?: EscolhaMeta;
  meta_du?: number | null;
  meta_du_mes?: number | null;
  setor_id: number | null;
  setor_cadastro: number | null;
};

export type EscolhaMeta = '100' | '80' | '60' | 'PROPORCIONAL' | 'SEM_META';

export type NovaMeta = { colaborador: number; escolha: EscolhaMeta; dias_uteis?: number; dias_uteis_mes?: number };

export type PilarMetaMes = {
  chave: string;
  nome: string;
  fixa: boolean;
  total: number | null;
  soma: number;
  situacao: 'ok' | 'falta' | 'sobra' | 'sem_meta';
  falta: number | null;
  sobra: number | null;
};

/** "Metas de <mês>" da loja: a meta de cada consultor por pilar (só com a competência do mês fechada). */
export type MetasDoMes = {
  mes_nome: string;
  competencia: string;
  pilares: PilarMetaMes[];
  linhas: { id: number; nome: string; rotulo: string; no_quadro: boolean; valores: { pilar: string; fixa: boolean; campo: string }[] }[];
  faltando: string[];
  sobrando: string[];
};

export type MetaDoMesSalva = {
  ok: boolean;
  msg: string;
  pilar: string;
  pilar_nome: string;
  fixa: boolean;
  meta: string;
  total: number | null;
  soma: number;
  situacao: PilarMetaMes['situacao'];
  falta: number;
  sobra: number;
};

export type LojaDetalhe = {
  loja: LojaResumo;
  coordenacao: string;
  pode_gerenciar: boolean;
  filtrando: boolean;
  pessoas: PessoaHC[];
  vagas: { id: number; cargo: string; observacao: string; aberta_em: string | null; aberta_por: string }[];
  vagas_previstas: { grupo: string; real: number; previsto: number }[];
  previsto: { funcao: string; quantidade: number }[];
  du_do_mes?: number;
  metas_mes?: MetasDoMes | null;
};

export type PessoaDetalhe =
  | (PessoaHC & {
      fora: false;
      loja: { id: number; nome: string } | null;
      carteira: string;
      historico: { quando: string; frase: string; origem: 'quadro' | 'cadastro' }[];
      pode_gerenciar: boolean;
      du_do_mes?: number;
    })
  | { id: number; nome: string; cargo: string; fora: true; loja_cadastro: string; ajuste: AjustePessoa; pode_gerenciar: boolean };

export type OpcoesQuadro = {
  cargos: string[];
  funcoes: string[];
  situacoes_ajuste: { valor: SituacaoAjuste; rotulo: string }[];
  afastamentos?: { valor: string; rotulo: string }[];
  setores: { id: number; nome: string }[];
};

export type NovoAjuste = { colaborador: number; funcao: string; setor: number | null; situacao: SituacaoAjuste; motivo: string; afastamento?: string };


// ── Ações (api_mobile/modulos/quadro_hc_acoes.py) ──────────────────────────

export type Resposta = { ok?: boolean; msg?: string; erro?: string };

export type SituacaoMov = 'AGENDADA' | 'APLICADA' | 'CANCELADA';

export type Movimentacao = {
  id: number;
  data: string;
  situacao: SituacaoMov;
  situacao_nome: string;
  resumo: string;
  observacao: string;
  lembrete: string;
  desligar: boolean;
  colaborador: { id: number; nome: string } | null;
  novo_setor: { id: number; nome: string } | null;
  novo_cargo: string;
  criado_por: string;
  criado_em: string | null;
  aplicado_por: string;
  aplicado_em: string | null;
  cancelado_por: string;
  cancelado_em: string | null;
  atrasada?: boolean;
};

export type Movimentacoes = { hoje: string; pode_gerenciar: boolean; para_hoje: number; agendadas: Movimentacao[]; historico: Movimentacao[] };

export type OpcoesMovimentacao = {
  hoje: string;
  pessoas: { id: number; nome: string; cargo: string; setor: number | null; loja: string }[];
  setores: { id: number; nome: string }[];
  cargos: string[];
  lembrete_dias_antes: number;
};

export type NovaMovimentacao = {
  colaborador?: number | null;
  data: string;
  novo_setor?: number | null;
  novo_cargo?: string;
  novo_nome?: string;
  desligar?: boolean;
  lembrete?: string;
  observacao?: string;
};

export type Simulacao = {
  resumo: string;
  agendar: boolean;
  data: string;
  quando: string;
  mudancas: { campo: string; antes: string; depois: string }[];
  impacto: { loja: string; linhas: { grupo: string; antes: number; depois: number }[]; total_antes: number; total_depois: number }[];
  avisos: string[];
};

export type CarteiraEdicao = {
  id: number;
  nome: string;
  ordem: number;
  coordenacao: string;
  coordenador: number | null;
  coordenador_nome: string;
  lojas: { id: number; nome: string }[];
};

export type Carteiras = {
  pode_gerenciar: boolean;
  carteiras: CarteiraEdicao[];
  coordenadores: { id: number; nome: string; cargo: string }[];
  lojas: { id: number; nome: string; carteira: number | null }[];
};

export type SalvarCarteira = { id?: number | null; nome: string; coordenador: number | null; coordenador_nome: string; ordem: number; lojas: number[] };

export type PapelAcesso = 'GERENCIAR' | 'VER';

export type Acessos = {
  papeis: { valor: PapelAcesso; rotulo: string }[];
  acessos: { id: number; papel: PapelAcesso; papel_nome: string; pessoa: { id: number; nome: string; cargo: string; setor: string }; liberado_por: string; liberado_em: string | null }[];
  usuarios: { id: number; nome: string; cargo: string; setor: string }[];
};

export type AcaoAcesso = { acao: 'adicionar' | 'salvar'; user: number; papel: PapelAcesso } | { acao: 'remover'; acesso: number };

export type SetorCurto = { id: number; nome: string };

export type CampoPrevia = { chave: string; campo: string; rotulo: string; antes: string; depois: string };

export type PessoaPrevia = {
  n: number;
  nome: string;
  cargo: string;
  casada: boolean;
  cadastro: string;
  como: string;
  cargo_cadastro: string;
  loja_cadastro: string;
  pendencia: string;
  avisos: string[];
  campos: CampoPrevia[];
  mov: { chave: string; texto: string; marcado: boolean } | null;
};

export type BlocoPrevia = {
  i: number;
  titulo: string;
  setor: SetorCurto | null;
  auto: SetorCurto | null;
  candidatos: SetorCurto[];
  /** '' = automático, '0' = sem loja, senão o id escolhido. */
  escolha: string;
  loja: boolean;
  escritorio: boolean;
  carteira: string;
  itens: number;
  total_pessoas: number;
  pessoas: PessoaPrevia[];
  sem_mudanca: string[];
  vagas: { n: number; cargo_planilha: string; cargo: string; observacao: string; chave: string; situacao: string }[];
  ausentes: { nome: string; cargo: string; login: string }[];
};

export type CarteiraPrevia = {
  i: number;
  titulo: string;
  nome: string;
  existente: boolean;
  coord_antes: string;
  coord_depois: string;
  mudar_coord: boolean;
  entrar: { nome: string; de: string }[];
  fora: string[];
  lojas: string[];
  chave: string;
};

export type Previa = {
  token: string;
  origem: string;
  lido_em: string | null;
  totais: Record<string, number>;
  pendencias: { tipo: string; onde: string; n: number; nome: string; motivo: string }[];
  blocos: BlocoPrevia[];
  carteiras: CarteiraPrevia[];
  setores: SetorCurto[];
};

export type ResumoImportacao = {
  origem: string;
  pessoas: number;
  campos: number;
  logs: number;
  observacoes: number;
  movimentacoes: number;
  vagas: number;
  carteiras: number;
  linhas: string[];
  erros: string[];
  nao_marcados: number;
  pendencias: Previa['pendencias'];
  ausentes: { loja: string; nome: string; cargo: string; login: string }[];
};

export type ArquivoPlanilha = { uri: string; name: string; mimeType?: string | null };

function parametros(f: FiltroQuadro) {
  const p: Record<string, string | number> = {};
  if (f.busca) p.busca = f.busca;
  if (f.carteira || f.carteira === 0) p.carteira = f.carteira;
  if (f.loja) p.loja = f.loja;
  if (f.cargo) p.cargo = f.cargo;
  if (f.rapido) p.rapido = f.rapido;
  if (f.sem_gerente) p.sem_gerente = 1;
  if (f.hc) p.hc = f.hc;
  return p;
}

export const quadroHC = {
  async quadro(filtro: FiltroQuadro) {
    const { data } = await api.get<Quadro>('/m/quadro_hc/', { params: parametros(filtro) });
    return data;
  },
  async opcoes() {
    const { data } = await api.get<OpcoesQuadro>('/m/quadro_hc/opcoes/');
    return data;
  },
  async loja(id: number, filtro: FiltroQuadro) {
    const { data } = await api.get<LojaDetalhe>(`/m/quadro_hc/loja/${id}/`, { params: parametros(filtro) });
    return data;
  },
  async pessoa(id: number) {
    const { data } = await api.get<PessoaDetalhe>(`/m/quadro_hc/pessoa/${id}/`);
    return data;
  },
  async salvarAjuste(ajuste: NovoAjuste) {
    const { data } = await api.post<{ ok: boolean; msg: string }>('/m/quadro_hc/ajuste/', ajuste);
    return data;
  },
  async salvarPrevisto(loja: number, quantidades: Record<string, number>) {
    const { data } = await api.post<{ ok: boolean; msg: string; loja: LojaDetalhe | null }>(`/m/quadro_hc/loja/${loja}/previsto/`, { quantidades });
    return data;
  },

  // Movimentações
  async movimentacoes() {
    const { data } = await api.get<Movimentacoes>('/m/quadro_hc/movimentacoes/');
    return data;
  },
  async opcoesMovimentacao() {
    const { data } = await api.get<OpcoesMovimentacao>('/m/quadro_hc/movimentacoes/opcoes/');
    return data;
  },
  async simular(m: NovaMovimentacao) {
    const { data } = await api.post<Simulacao>('/m/quadro_hc/movimentacoes/simular/', m);
    return data;
  },
  async movimentar(m: NovaMovimentacao) {
    const { data } = await api.post<Resposta & { situacao: SituacaoMov; id: number }>('/m/quadro_hc/movimentacoes/nova/', m);
    return data;
  },
  async aplicarMovimentacao(id: number) {
    const { data } = await api.post<Resposta>(`/m/quadro_hc/movimentacoes/${id}/aplicar/`);
    return data;
  },
  async cancelarMovimentacao(id: number) {
    const { data } = await api.post<Resposta>(`/m/quadro_hc/movimentacoes/${id}/cancelar/`);
    return data;
  },

  // Observação, vagas e meta
  async salvarObservacao(colaborador: number, texto: string) {
    const { data } = await api.post<Resposta & { texto: string }>('/m/quadro_hc/observacao/', { colaborador, texto });
    return data;
  },
  async abrirVaga(setor: number, cargo: string, observacao: string) {
    const { data } = await api.post<Resposta>('/m/quadro_hc/vagas/', { setor, cargo, observacao });
    return data;
  },
  async fecharVaga(id: number) {
    const { data } = await api.post<Resposta>(`/m/quadro_hc/vagas/${id}/fechar/`);
    return data;
  },
  async salvarMeta({ colaborador, escolha, dias_uteis, dias_uteis_mes }: NovaMeta) {
    const corpo = /^\d+$/.test(escolha) ? { colaborador, percentual: Number(escolha) } : { colaborador, modo: escolha, dias_uteis, dias_uteis_mes };
    // metas_mes: trocar a % meta refaz a divisão deste mês em diante (Gerenciamento de metas e, fechada, Power BI);
    // ``msg`` diz mês a mês o que foi refeito e onde (quadro_hc/views.py:meta_proporcional).
    const { data } = await api.post<
      Resposta & { percentual: number; escolha: EscolhaMeta; fator: number; rotulo: string; metas_mes?: { refeitas: number } | null }
    >('/m/quadro_hc/meta/', corpo);
    return data;
  },
  /** Meta de um consultor num pilar, à mão (só a do mês, competência fechada); vazio tira a meta. */
  async salvarMetaDoMes(setor: number, colaborador: number, pilar: string, meta: string, competencia: string) {
    const { data } = await api.post<MetaDoMesSalva>('/m/quadro_hc/meta-do-mes/', { setor, colaborador, pilar, meta, competencia });
    return data;
  },

  // Carteiras
  async carteiras() {
    const { data } = await api.get<Carteiras>('/m/quadro_hc/carteiras/');
    return data;
  },
  async salvarCarteira(c: SalvarCarteira) {
    const { data } = await api.post<Resposta>('/m/quadro_hc/carteiras/salvar/', c);
    return data;
  },
  async excluirCarteira(id: number) {
    const { data } = await api.post<Resposta>(`/m/quadro_hc/carteiras/${id}/excluir/`);
    return data;
  },

  // Acessos (SUPERADMIN)
  async acessos() {
    const { data } = await api.get<Acessos>('/m/quadro_hc/acessos/');
    return data;
  },
  async mudarAcesso(acao: AcaoAcesso) {
    const { data } = await api.post<Acessos & Resposta>('/m/quadro_hc/acessos/', acao);
    return data;
  },

  // Importar a planilha
  async lerPlanilha(origem: { arquivo?: ArquivoPlanilha; link?: string }, tokenAnterior?: string) {
    if (origem.arquivo) {
      const corpo = new FormData();
      // React Native aceita {uri, name, type} no FormData.
      corpo.append('arquivo', { uri: origem.arquivo.uri, name: origem.arquivo.name, type: origem.arquivo.mimeType || 'application/octet-stream' } as unknown as Blob);
      if (tokenAnterior) corpo.append('token_anterior', tokenAnterior);
      const { data } = await api.post<Previa>('/m/quadro_hc/importar/', corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
      return data;
    }
    const { data } = await api.post<Previa>('/m/quadro_hc/importar/', { link: origem.link ?? '', token_anterior: tokenAnterior ?? '' }, { timeout: 120000 });
    return data;
  },
  async previa(token: string, escolhas: Record<string, string>) {
    const { data } = await api.post<Previa>(`/m/quadro_hc/importar/${token}/previa/`, { escolhas }, { timeout: 120000 });
    return data;
  },
  async aplicarImportacao(token: string, escolhas: Record<string, string>, itens: string[]) {
    const { data } = await api.post<ResumoImportacao>(`/m/quadro_hc/importar/${token}/aplicar/`, { escolhas, itens }, { timeout: 180000 });
    return data;
  },
  async descartarImportacao(token: string) {
    const { data } = await api.post<Resposta>(`/m/quadro_hc/importar/${token}/descartar/`);
    return data;
  },

  // Exportar
  async linkExportacao(filtro: FiltroQuadro) {
    const p = parametros(filtro);
    delete p.hc; // a planilha da web não tem o filtro falta/sobra
    if (p.sem_gerente) p.sem_gerente = '1';
    const { data } = await api.get<{ url: string; nome: string }>('/m/quadro_hc/exportar/', { params: p });
    return data;
  },
};
