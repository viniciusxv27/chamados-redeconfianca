/** Módulo Vini Renova (/api/mobile/v1/m/renova/): avaliação de aparelho usado, aprovação, chegada, gestão e Visão Renova do SAP. */
import { api } from '../api';
import type { Pagina } from '../tipos';

const R = '/m/renova';

export type Opcao = { valor: string; rotulo: string };
export type Loja = { id: number; nome: string };
export type Situacao = { codigo: 'APROVACAO' | 'A_CAMINHO' | 'CHEGOU' | 'NAO_CHEGOU' | 'REPROVADA'; rotulo: string };

export type AcessoRenova = {
  renova: boolean;
  fazer: boolean;
  receber: boolean;
  gerente: boolean;
  gestao: boolean;
  superadmin: boolean;
  excluir: boolean;
  visao_sap: boolean;
  visao_sap_gestor: boolean;
  aguardando_chegada: number;
  a_aprovar_na_loja: number;
};

export type RenovaResumo = {
  id: number;
  codigo: string;
  aparelho: string;
  cor: string | null;
  imei1: string;
  loja: string | null;
  vendedor: string;
  criado_em: string | null;
  data_avaliacao: string | null;
  padrao: string | null;
  valor: number | null;
  situacao: Situacao;
  aprovacao: string;
  aprovacao_nome: string;
  recebimento: 'PENDENTE' | 'CHEGOU' | 'NAO_CHEGOU';
  recebimento_nome: string;
  numero_venda: string | null;
  alertas: number;
  chamado_id: number | null;
  pode_aprovar: boolean;
};

export type KpisRenova = { total: number; no_mes: number; a_aprovar: number; aguardando: number; chegaram: number; nao_chegaram: number };

export type FiltroRenova = { q?: string; recebimento?: string; aprovacao?: string; loja?: number; mes?: string };

export type PaginaRenova = Pagina<RenovaResumo> & {
  acesso?: AcessoRenova;
  kpis?: KpisRenova;
  lojas?: Loja[];
  opcoes?: { recebimento: Opcao[]; aprovacao: Opcao[] };
  sem_categoria?: boolean;
  caminho_configuracao?: string | null;
};

export type ItemResposta = { chave: string; titulo: string; valor: string | null; rotulo: string; nota: string | null };
export type Motivo = { letra: string; texto: string };

export type RenovaDetalhe = RenovaResumo & {
  marca: string;
  modelo: string;
  armazenamento: string;
  imei2: string | null;
  padrao_nome: string | null;
  padrao_motivos: Motivo[];
  saude_bateria: number | null;
  tabela: { modelo: string; armazenamento: string; valor_a: number } | null;
  itens_obrigatorios: { chave: string; titulo: string; feito: boolean }[];
  funcionalidades: ItemResposta[];
  estetica: ItemResposta[];
  observacoes: string | null;
  parecer: string;
  parecer_nome: string;
  vendedor_cpf: string | null;
  criado_por: string | null;
  aparelho_novo: string | null;
  cliente_nome: string | null;
  cliente_cpf: string | null;
  contrato_cidade: string | null;
  chamado: { id: number; status: string | null; status_nome: string | null } | null;
  aprovacao_por: string | null;
  aprovacao_em: string | null;
  aprovacao_obs: string | null;
  recebido_por: string | null;
  recebido_em: string | null;
  recebimento_obs: string | null;
  gerentes: string[];
  setor_recebedor: string | null;
  fotos: { id: number; tipo: string; titulo: string; url: string }[];
  acoes: { decidir: boolean; marcar_chegada: boolean; reabrir_chamado: boolean; editar_venda: boolean; excluir: boolean; etiqueta: boolean; contrato: boolean };
  numero_venda_max: number;
  recebimentos: Opcao[];
  caminhos: { web: string; etiqueta: string; contrato: string };
  consulta_imei_url: string;
};

export type RespostaAcao = { mensagem: string; aviso: string | null; renova: RenovaDetalhe | null };

// ── Formulário da avaliação ──────────────────────────────────────────────────

export type ItemChecklist = { chave: string; titulo: string; descricao: string; passos: string[] };
export type Passo = {
  chave: string;
  titulo: string;
  itens: string[];
  numerado: boolean;
  alerta: string | null;
  faixas: { cor: string | null; faixa: string | null; texto: string }[];
};
export type PrecoTela = { id: number; marca: string; modelo: string; armazenamento: string; valores: Record<string, number> };

export type FormularioRenova = {
  padroes: { data_avaliacao: string; data_responsavel: string; vendedor_nome: string; vendedor_cpf: string; loja: number | null };
  lojas: Loja[];
  outros_setores: Loja[];
  modelos: string[];
  precos: PrecoTela[];
  padroes_avaliacao: { letra: string; nome: string }[];
  itens_obrigatorios: ItemChecklist[];
  funcionalidades: ItemChecklist[];
  estetica: ItemChecklist[];
  opcoes_funcionalidade: Opcao[];
  opcoes_estetica: Opcao[];
  fotos: { chave: string; titulo: string; descricao: string; obrigatoria: boolean }[];
  foto_consulta: { chave: string; titulo: string; descricao: string };
  fotos_avaria_max: number;
  etapas: { numero: number; titulo: string }[];
  etapa_do_erro: Record<string, number>;
  passos: Passo[];
  lojas_contrato: Record<string, { cidade: string; cnpj: string }>;
  contrato_empresa: string;
  consulta_imei_url: string;
  observacao_item_max: number;
  numero_venda_max: number;
  sem_categoria: boolean;
};

export type Previa = {
  padrao: string;
  padrao_nome: string | null;
  motivos: Motivo[];
  valor: number | null;
  na_tabela: boolean;
  valores: Record<string, number> | null;
};

export type ArquivoLocal = { uri: string; nome: string; tipo: string };

/** O que a tela junta para enviar: os MESMOS nomes de campo do formulário da web. */
export type EnvioRenova = {
  campos: Record<string, string>;
  fotos: Record<string, ArquivoLocal | null>;
  avarias: ArquivoLocal[];
};

export type RespostaNova = { id: number; codigo: string; mensagem: string; aviso: string | null; etiqueta: string; contrato: string };

// ── Materiais ────────────────────────────────────────────────────────────────

export type TabelaRenova = {
  padroes: { letra: string; nome: string; cor: string; criterios: string[]; desconto: number }[];
  precos: { id: number; modelo: string; armazenamento: string; valores: { letra: string; nome: string; valor: number | null }[] }[];
  atualizado_em: string | null;
  imagem: string | null;
};

export type PassoAPasso = { passos: Passo[]; imagem: string | null; imagem_checklist: string | null };

// ── Gestão ───────────────────────────────────────────────────────────────────

export type FiltroGestao = { q?: string; situacao?: string; loja?: number; de?: string; ate?: string };
export type LinhaGestao = RenovaResumo & {
  aprovacao_por: string | null;
  aprovacao_em: string | null;
  recebido_por: string | null;
  recebido_em: string | null;
  recebimento_obs: string | null;
};
export type PaginaGestao = Pagina<LinhaGestao> & {
  resumo?: { codigo: string; rotulo: string; quantidade: number; valor: number }[];
  situacoes?: Opcao[];
  lojas?: Loja[];
  planilha?: string;
};

// ── Visão Renova (SAP) ───────────────────────────────────────────────────────

export type SituacaoSap = 'sem_chamado' | 'com_chamado' | 'concluidas' | 'dispensadas' | 'todas';
export type FiltroSap = { situacao: SituacaoSap; mes?: string; loja?: string; q?: string };
export type VendaSap = {
  id: number;
  ordem: string;
  nota: string | null;
  data_fatura: string | null;
  loja: string | null;
  sem_loja: boolean;
  escritorio: string | null;
  cliente: string | null;
  cpf: string | null;
  vendas_vivogo: string[];
  aparelho: string | null;
  imei: string | null;
  valor_faturado: number | null;
  desconto: number | null;
  chamado: {
    id: number;
    status: string;
    status_nome: string;
    concluido: boolean;
    concluido_em: string | null;
    atendente: string | null;
    como: string | null;
    manual: boolean;
  } | null;
  dispensada: boolean;
  dispensada_por: string | null;
  dispensada_em: string | null;
  observacao: string | null;
  cobrancas: number;
  ultima_cobranca_em: string | null;
  pendente: boolean;
};
export type PaginaSap = Pagina<VendaSap> & {
  situacao?: SituacaoSap;
  situacoes?: { valor: SituacaoSap; rotulo: string; n: number }[];
  meses?: Opcao[];
  lojas?: Loja[];
  tem_sem_loja?: boolean;
  tem_espelho?: boolean;
  atualizado_em?: string | null;
  e_gestor?: boolean;
  caminho_web?: string;
};

function corpoDoEnvio(e: EnvioRenova) {
  const corpo = new FormData();
  Object.entries(e.campos).forEach(([k, v]) => corpo.append(k, v));
  Object.entries(e.fotos).forEach(([chave, a]) => {
    if (a) corpo.append(`foto_${chave}`, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
  });
  e.avarias.forEach((a) => corpo.append('foto_avaria', { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob));
  return corpo;
}

export const renova = {
  async inicio(f: FiltroRenova, pagina: number) {
    const { data } = await api.get<PaginaRenova>(`${R}/`, { params: { ...f, pagina } });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<RenovaDetalhe>(`${R}/${id}/`);
    return data;
  },
  async aprovacao(id: number, decisao: 'aprovar' | 'reprovar', observacao: string) {
    const { data } = await api.post<RespostaAcao>(`${R}/${id}/aprovacao/`, { decisao, observacao });
    return data;
  },
  async recebimento(id: number, situacao: string, observacao: string) {
    const { data } = await api.post<RespostaAcao>(`${R}/${id}/recebimento/`, { situacao, observacao });
    return data;
  },
  async abrirChamado(id: number) {
    const { data } = await api.post<RespostaAcao>(`${R}/${id}/abrir-chamado/`);
    return data;
  },
  async venda(id: number, numero_venda: string) {
    const { data } = await api.post<RespostaAcao>(`${R}/${id}/venda/`, { numero_venda });
    return data;
  },
  async previaExclusao(id: number) {
    const { data } = await api.get<{ codigo: string; resumo: string; chamado_id: number | null; fotos: number; tem_contrato: boolean }>(`${R}/${id}/excluir/`);
    return data;
  },
  async excluir(id: number, confirmacao: string) {
    const { data } = await api.post<{ mensagem: string; excluida: boolean }>(`${R}/${id}/excluir/`, { confirmacao });
    return data;
  },
  async formulario() {
    const { data } = await api.get<FormularioRenova>(`${R}/formulario/`);
    return data;
  },
  async previa(corpo: { funcionalidades: Record<string, string>; estetica: Record<string, string>; saude_bateria: string; modelo: string; armazenamento: string }) {
    const { data } = await api.post<Previa>(`${R}/previa/`, corpo);
    return data;
  },
  async enviar(e: EnvioRenova) {
    const { data } = await api.post<RespostaNova>(`${R}/nova/`, corpoDoEnvio(e), { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000 });
    return data;
  },
  async tabela() {
    const { data } = await api.get<TabelaRenova>(`${R}/tabela/`);
    return data;
  },
  async passoAPasso() {
    const { data } = await api.get<PassoAPasso>(`${R}/passo-a-passo/`);
    return data;
  },
  async gestao(f: FiltroGestao, pagina: number) {
    const { data } = await api.get<PaginaGestao>(`${R}/gestao/`, { params: { ...f, pagina } });
    return data;
  },
  async sap(f: FiltroSap, pagina: number) {
    const { data } = await api.get<PaginaSap>(`${R}/sap/`, { params: { ...f, pagina } });
    return data;
  },
  async marcarSap(id: number, corpo: { acao: 'ligar' | 'dispensar' | 'reabrir'; chamado?: string; observacao?: string }) {
    const { data } = await api.post<{ mensagem: string; venda: VendaSap | null }>(`${R}/sap/${id}/marcar/`, corpo);
    return data;
  },
};
