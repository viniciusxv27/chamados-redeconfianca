/**
 * Módulo Fibras (/api/mobile/v1/m/fibras/): a lista do /fibras/ com categorias, filtros e a faixa da
 * validação; a ficha com edição à mão (status, agendamento, ORDEM), tratativa e chat; relatório;
 * Validação Base × Esteira; importação da Esteira (prévia → aplicar) e acessos (SUPERADMIN).
 */
import { api } from '../api';

export type PodeFibras = {
  ver: boolean;
  loja: boolean;
  rede: boolean;
  status: boolean;
  importar: boolean;
  validacao: boolean;
  exportar: boolean;
  tratativa: boolean;
  acessos: boolean;
};

export type OpcaoStatus = { valor: string; rotulo: string };

export type VendaFibra = {
  id: number;
  venda: string;
  ordem: string;
  protocolo: string;
  assertividade: string;
  endereco_divergente: boolean;
  detalhe_endereco: string;
  b2b: boolean;
  cliente: string;
  endereco: string;
  cpf: string;
  acesso: string;
  plano: string;
  valor: number;
  vendedor: string;
  pdv: string;
  data: string | null;
  agendamento: string | null;
  agendamento_manual: boolean;
  status: string;
  status_rotulo: string;
  status_manual: boolean;
  status_esteira_bruto: string;
  categoria: string;
  nao_localizado: boolean;
  pendente_antigo: boolean;
  porque: string;
  porque_detalhes: string[];
  retorno: string;
  nova_resposta: boolean;
};

export type FiltroFibras = {
  de?: string;
  ate?: string;
  /** 'todos' = sem período (a web abre no mês da última Esteira até o fim do mês corrente). */
  periodo?: 'todos' | '';
  pdv?: string;
  vendedor?: string;
  venda?: string;
  ordem?: string;
  b2b?: boolean;
  status?: string;
  val?: string;
  busca?: string;
};

export type CartaoValidacao = { chave: string; rotulo: string; detalhe: string; n: number; filtro: string };

export type ListaFibras = {
  pagina: number;
  total: number;
  tem_mais: boolean;
  resultados: VendaFibra[];
  // Só na página 1:
  pode?: PodeFibras;
  periodo?: { de: string | null; ate: string | null; rotulo: string };
  filtros?: { pdv: string; vendedor: string; venda: string; ordem: string; b2b: boolean; status: string; val: string };
  situacoes?: { chave: string; rotulo: string; n: number; total: number }[];
  total_valor?: number;
  status_escolha?: OpcaoStatus[];
  validacao?: {
    cartoes: CartaoValidacao[];
    nao_lancada: number | null;
    importacao: { nome: string; em: string; por: string | null } | null;
    cruzamento: { em: string; por: string | null; origem: string } | null;
  };
  cruzar?: { ini: string; fim: string };
  fim_esteira?: string | null;
  inconsistencias?: number;
};

export type Incidente = {
  id: number;
  observacao: string;
  status: string;
  status_rotulo: string;
  resposta: string;
  aberto_por: string | null;
  aberto_em: string;
  respondido_por: string | null;
  atualizado_em: string;
  suporte: boolean;
};

export type Historico = { id: number; de: string; de_rotulo: string; para: string; para_rotulo: string; retorno: string; por: string | null; em: string };

export type FichaFibra = VendaFibra & {
  cpf_formatado: string;
  pilar: string;
  servico_tecnico: string;
  adabas: string;
  ordem_planilha: number | null;
  sla_agenda: string;
  motivo_esteira: string;
  etapa_instalacao: string;
  status_esteira: string | null;
  status_esteira_rotulo: string;
  status_manual_por: string | null;
  status_manual_em: string | null;
  agendamento_manual_por: string | null;
  agendamento_manual_em: string | null;
  agendamento_esteira: string | null;
  tem_esteira: boolean;
  ordem_manual: string;
  cruzamento: { status: string; metodo: string; motivo: string; observacao: string; comentario: string; endereco: string };
  primeira_sincronizacao: string | null;
  ultima_sincronizacao: string | null;
  ultima_esteira: string | null;
  incidentes: Incidente[];
  historico: Historico[];
  status_escolha: OpcaoStatus[];
  pode: PodeFibras;
};

export type RespostaVenda = { ok: boolean; mensagem: string; venda: FichaFibra };

export type MensagemChat = { id: number; autor: string | null; minha: boolean; texto: string; em: string };
export type ChatFibra = { venda: string; cliente: string; suporte: boolean; protocolo: string; mensagens: MensagemChat[] };

export type RelatorioFibras = {
  periodo: { de: string | null; ate: string | null; rotulo: string };
  total: number;
  receita_total: number;
  blocos: { chave: string; rotulo: string; n: number; receita: number; percentual: number }[];
  cancelados: { n: number; receita: number; percentual: number };
  instalados: { n: number; receita: number; percentual: number };
  nao_localizados: { n: number; receita: number; percentual: number; itens: { venda: string; pdv: string; vendedor: string }[] };
  motivos: { motivo: string; n: number }[];
  top_vendedores: { vendedor: string; n: number; receita: number }[];
};

export type Inconsistencia = { id: number; ordem: string; status: string; vezes: number; primeira: string; ultima: string };

export type Kpis = Partial<Record<'linhas' | 'pedidos' | 'alta' | 'media' | 'muito_baixa' | 'manual' | 'nao_localizada' | 'b2b' | 'nao_lancada' | 'exato' | 'end_diverge' | 'end_confere', number>>;

export type CruzamentoInfo = { id: number; em: string; por: string | null; origem: string; ini: string | null; fim: string | null; janela: number; kpis: Kpis };

export type EstadoValidacao = {
  arquivos: { chave: 'go' | 'an' | 'lj'; rotulo: string; ok: boolean; linhas: number; nome: string; detalhe: string; ausentes?: string[] }[];
  ajustes: { manuais: number; rejeitados: number; comentarios: number };
  lojas: { filial: string; adabas: string; pdv: string; origem: string }[];
  opcoes_lojas: { adabas: string; pdv: string }[];
  fora_go: { adabas: string; pdv: string }[];
  escopo: { ini: string; fim: string; janela: number; lojas: string[]; etapas: string[]; lojas_todas: number } | null;
  erro: string | null;
  cruzamento: CruzamentoInfo | null;
};

export type LinhaResultado = Record<string, string | number | boolean | null>;
export type ResultadoValidacao = {
  cruzamento: { quando: string; por: string; origem: string; kpis: Kpis } | null;
  contagem: Record<string, number>;
  resultados: LinhaResultado[];
  pagina: number;
  total: number;
  tem_mais: boolean;
};

export type TabelaBase = { colunas: string[]; linhas: (string | number | boolean | null)[][] };

export type PedidoValidacao = {
  pid: number;
  ordem: string;
  assertividade: string;
  status: string;
  motivo: string;
  metodo: string;
  obs: string;
  endereco: string;
  end_det: string;
  comentario: string;
  manual: boolean;
  rejeitadas: string[];
  venda: { filial: string; data: string; vendedor: string; protocolo: string; formato: string; adabas: string; loja: string; endereco: string; cliente: string; kanban: string };
  linhas: { servico: string; venda: string; plano: string; cpf: string }[];
  analitico: Record<string, string>;
  sugestoes: TabelaBase;
};

export type AcaoOrdem = 'confirmar' | 'rejeitar' | 'vincular' | 'desfazer' | 'comentar';

export type ArquivoPlanilha = { uri: string; name: string; mimeType?: string | null };

export type PreviaEsteira = {
  nome: string;
  formato: string;
  linhas: number;
  ordens: number;
  lojas: number;
  colunas_originais: number;
  ausentes: string[];
  periodo: { ini: string; fim: string } | null;
  por_etapa: { rotulo: string; n: number }[];
  por_status: { rotulo: string; n: number }[];
  amostra: { ordem: string; adabas: string; data: string; etapa: string; status: string; vendedor: string }[];
  atual: { nome: string; linhas: number; em: string; por: string | null } | null;
  assinatura: string;
};

export type FuncaoFibras = { chave: string; rotulo: string; descricao: string; exige: string[] };
export type PessoaAcesso = {
  id: number;
  nome: string;
  email: string;
  setor: string | null;
  ativo_no_portal: boolean;
  superadmin: boolean;
  acesso: { chaves: string[]; ativo: boolean; observacao: string; concedido_por: string | null; atualizado_em: string } | null;
};
export type AcessosFibras = {
  funcoes: FuncaoFibras[];
  pessoas: PessoaAcesso[];
  contagem: { com: number; superadmin: number };
  historico: { id: number; pessoa: string; antes: string; depois: string; por: string; em: string }[];
};

type Ok = { ok: boolean; mensagem: string };
const LONGO = 300000; // cruzar/importar sincronizam o Vivo GO e cruzam a rede: pode passar de um minuto

function parametros(f: FiltroFibras, pagina = 1) {
  const p: Record<string, string> = { pagina: String(pagina) };
  for (const [k, v] of Object.entries(f)) {
    if (v === undefined || v === '' || v === false) continue;
    p[k] = v === true ? '1' : String(v);
  }
  return p;
}

function arquivoNoCorpo(arquivo: ArquivoPlanilha, extra?: Record<string, string>) {
  const corpo = new FormData();
  // React Native aceita {uri, name, type} no FormData.
  corpo.append('arquivo', { uri: arquivo.uri, name: arquivo.name, type: arquivo.mimeType || 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' } as unknown as Blob);
  for (const [k, v] of Object.entries(extra ?? {})) corpo.append(k, v);
  return corpo;
}

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: LONGO };

export const fibras = {
  async lista(f: FiltroFibras, pagina = 1) {
    const { data } = await api.get<ListaFibras>('/m/fibras/lista/', { params: parametros(f, pagina), timeout: 60000 });
    return data;
  },
  async inconsistencias() {
    const { data } = await api.get<{ resultados: Inconsistencia[] }>('/m/fibras/inconsistencias/');
    return data.resultados;
  },
  async venda(id: number) {
    const { data } = await api.get<FichaFibra>(`/m/fibras/${id}/`);
    return data;
  },
  async mudarStatus(id: number, status: string, retorno?: string) {
    const corpo: Record<string, string> = { status };
    if (retorno !== undefined) corpo.retorno = retorno;
    const { data } = await api.post<RespostaVenda>(`/m/fibras/${id}/status/`, corpo);
    return data;
  },
  async mudarAgendamento(id: number, iso: string) {
    const { data } = await api.post<RespostaVenda>(`/m/fibras/${id}/agendamento/`, { data: iso });
    return data;
  },
  async seguirEsteira(id: number, campo: 'status' | 'agendamento' | '') {
    const { data } = await api.post<RespostaVenda>(`/m/fibras/${id}/seguir-esteira/`, { campo });
    return data;
  },
  async abrirIncidente(id: number, observacao: string) {
    const { data } = await api.post<RespostaVenda>(`/m/fibras/${id}/incidente/`, { observacao });
    return data;
  },
  async chat(id: number) {
    const { data } = await api.get<ChatFibra>(`/m/fibras/${id}/chat/`);
    return data;
  },
  async enviarChat(id: number, texto: string) {
    const { data } = await api.post<ChatFibra>(`/m/fibras/${id}/chat/`, { texto });
    return data;
  },
  async relatorio(de?: string, ate?: string) {
    const { data } = await api.get<RelatorioFibras>('/m/fibras/relatorio/', { params: { de: de ?? '', ate: ate ?? '' }, timeout: 60000 });
    return data;
  },
  async linkExportacao(params: { tipo: 'excel' | 'canceladas' | 'todas' | 'validacao'; de?: string; ate?: string; status?: string; o?: string }) {
    const { data } = await api.get<{ url: string; nome: string }>('/m/fibras/exportar/', { params });
    return data;
  },

  // Validação
  async validacao() {
    const { data } = await api.get<EstadoValidacao>('/m/fibras/validacao/', { timeout: 60000 });
    return data;
  },
  async cruzar(ini: string, fim: string, janela?: number) {
    const { data } = await api.post<Ok & { cruzamento: CruzamentoInfo }>('/m/fibras/validacao/cruzar/', { ini, fim, ...(janela !== undefined ? { janela } : {}) }, { timeout: LONGO });
    return data;
  },
  async sincronizar() {
    const { data } = await api.post<Ok>('/m/fibras/validacao/sincronizar/', {}, { timeout: LONGO });
    return data;
  },
  async resultado(f: { aba: 'go' | 'nl'; status?: string; busca?: string }, pagina = 1) {
    const { data } = await api.get<ResultadoValidacao>('/m/fibras/validacao/resultado/', { params: { ...f, pagina }, timeout: 60000 });
    return data;
  },
  async base(tipo: 'go' | 'an' | 'lj') {
    const { data } = await api.get<TabelaBase>('/m/fibras/validacao/previa/', { params: { tipo }, timeout: 60000 });
    return data;
  },
  async salvarLojas(mapa: Record<string, string>) {
    const { data } = await api.post<Ok & { estado: EstadoValidacao }>('/m/fibras/validacao/lojas/', { mapa }, { timeout: LONGO });
    return data;
  },
  async limparAjustes() {
    const { data } = await api.post<Ok & { estado: EstadoValidacao }>('/m/fibras/validacao/ajustes/limpar/', {}, { timeout: LONGO });
    return data;
  },
  async pedido(id: number) {
    const { data } = await api.get<Ok & { pedido: PedidoValidacao }>(`/m/fibras/${id}/ordem/`, { timeout: 60000 });
    return data.pedido;
  },
  async ajustarOrdem(id: number, acao: AcaoOrdem, ordem?: string, comentario?: string) {
    const corpo: Record<string, string> = { acao, ordem: ordem ?? '' };
    if (comentario !== undefined) corpo.comentario = comentario;
    const { data } = await api.post<Ok & { pedido: PedidoValidacao }>(`/m/fibras/${id}/ordem/`, corpo, { timeout: LONGO });
    return data;
  },

  // Importar a Esteira
  async previaEsteira(arquivo: ArquivoPlanilha) {
    const { data } = await api.post<PreviaEsteira>('/m/fibras/importar/previa/', arquivoNoCorpo(arquivo), MULTIPART);
    return data;
  },
  async aplicarEsteira(arquivo: ArquivoPlanilha, assinatura: string) {
    const { data } = await api.post<Ok>('/m/fibras/importar/aplicar/', arquivoNoCorpo(arquivo, { assinatura }), MULTIPART);
    return data;
  },

  // Acessos (SUPERADMIN)
  async acessos() {
    const { data } = await api.get<AcessosFibras>('/m/fibras/acessos/');
    return data;
  },
  async pessoas(busca: string) {
    const { data } = await api.get<{ resultados: PessoaAcesso[] }>('/m/fibras/acessos/pessoas/', { params: { busca } });
    return data.resultados;
  },
  async salvarAcesso(corpo: { user: number; permissoes?: string[]; ativo?: boolean; observacao?: string; remover?: boolean }) {
    const { data } = await api.post<Ok>('/m/fibras/acessos/salvar/', corpo);
    return data;
  },
};
