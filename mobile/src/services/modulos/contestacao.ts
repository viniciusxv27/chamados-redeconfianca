/**
 * Módulo Contestação (/api/mobile/v1/m/contestacao/): a base de exclusões do ciclo, o Sim/Não de
 * cada venda, o carrinho (conferência no servidor e envio em pedaços), minhas contestações e a
 * gestão (análise, carrinho do gestor, dashboard, exportações, histórico).
 */
import { api } from '../api';

const B = '/m/contestacao';
const G = `${B}/gestao`;
const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 };

export type Arquivo = { uri: string; nome: string; tipo: string };
export type Opcao = { valor: string; rotulo: string };
export type Pessoa = { id: number; nome: string } | null;

export type Janela = {
  tem_sincronizacao: boolean;
  bloqueada: boolean;
  expirada: boolean;
  ultima_sincronizacao: string | null;
  prazo: string | null;
  restante_segundos: number;
  restante: string;
  liberacao_avulsa: { setor: string; prazo: string | null; motivo: string } | null;
};

export type Balanco = {
  enviadas: number;
  valor_enviado: number;
  no_carrinho: number;
  prontas: number;
  paradas: number;
  paradas_detalhe: { rotulo: string; quantas: number }[];
  desde: string | null;
};

export type VendaBasica = {
  id: number;
  filial: string;
  vendedor: string;
  cliente: string;
  cpf_cnpj: string;
  pilar: string;
  plano: string;
  receita: number | null;
  recebido: number | null;
  data_venda: string;
  numero_venda: string;
  numero_acesso: string;
  imei: string;
  gerente: string;
  coordenacao: string;
  observacao: string;
  tipo: string;
};

export type Nao = {
  justificativa: string;
  respondido_por: string | null;
  em: string | null;
  cn: string | null;
  situacao_cn: 'aguardando' | 'de_acordo' | 'automatico' | 'discorda' | 'mantido' | 'sem_cn';
  situacao_cn_rotulo: string;
  prazo_cn: string | null;
  cn_respondido_em: string | null;
  cn_motivo: string;
  gerente_resposta: string;
  mantido_por: string | null;
  eu_dou_de_acordo: boolean;
  /** Discordar segue só do CN (o SUPERADMIN só dá o de acordo, pelo CN). */
  eu_discordo?: boolean;
  /** O de acordo seria dado em nome do CN (SUPERADMIN): fica no histórico com o nome de quem deu. */
  pelo_cn?: boolean;
  /** Quem deu o de acordo, quando não foi o próprio CN ("dado por X, pelo CN"). */
  de_acordo_dado_por?: string | null;
  posso_manter: boolean;
  venda?: VendaBasica;
};

export type Trava = {
  isento: boolean;
  travado: boolean;
  faltam: number;
  lojas: { filial: string; faltam: number; mais: number; itens: { id: number; vendedor: string; cliente: string; pilar: string; valor: string; situacao: string; rotulo: string }[] }[];
};

export type Participante = {
  vendedor: string;
  cn: string | null;
  total: number;
  contestada: number;
  sim: number;
  nao: number;
  sim_incompleto: number;
  pendente: number;
  faltam: number;
  cn_aguardando: number;
  cn_discorda: number;
  respondido: boolean;
};

export type Equipe = {
  papel: 'central' | 'gerente' | 'cn' | 'outro';
  pode_enviar: boolean;
  para_enviar: number;
  para_enviar_liberado: number;
  faltam: number;
  aguardando: number;
  prazo_horas: number;
  sim_do_cn: number;
  pendentes_do_gerente: number;
  total_do_cn: number;
  trava: Trava | null;
  lojas: { filial: string; faltam: number; para_enviar: number; cn_aguardando: number; cn_discorda: number; travada: boolean; participantes: Participante[] }[];
  naos: Nao[];
  discordancias: Nao[];
};

export type Permissoes = {
  contestar: boolean;
  gerenciar: boolean;
  dashboard: boolean;
  sincronizar: boolean;
  liberar_setor: boolean;
  gestores_globais: boolean;
  resumo_whatsapp: boolean;
  valores: boolean;
  minhas: boolean;
};

export type Resumo = {
  papel: Equipe['papel'];
  janela: Janela;
  lote: { id: number; criado_em: string | null; registros: number } | null;
  balanco: Balanco;
  equipe: Equipe;
  valores_divergentes: number;
  antigas: number;
  min_justificativa: number;
  lote_envio: number;
  permissoes: Permissoes;
};

export type SituacaoVenda = 'contestada' | 'sim' | 'nao' | 'sim_incompleto' | 'pendente';

export type Venda = VendaBasica & {
  situacao: SituacaoVenda;
  situacao_rotulo: string;
  contestacao: { id: number; status: string; status_rotulo: string } | null;
  meu_rascunho: { motivo: string; tem_evidencia: boolean; evidencia_nome: string; evidencia: string | null } | null;
  sim_de_outro: { nome: string; em: string | null; tem_evidencia: boolean } | null;
  nao: Nao | null;
  pode_responder: boolean;
  do_ciclo?: boolean;
  historico?: { id: number; status_rotulo: string; criada_em: string | null }[];
};

export type PaginaVendas = {
  resultados: Venda[];
  pagina: number;
  total: number;
  tem_mais: boolean;
  receita_total?: number;
  pilares?: string[];
  filiais?: string[];
  antigas?: boolean;
  bloqueada?: boolean;
};

export type FiltroVendas = { q?: string; pilar?: string; filial?: string; vendedor?: string; sem_resposta?: boolean; antigas?: boolean };

export type ItemCarrinho = {
  exclusion_id: number;
  reason: string;
  has_attachment: boolean;
  attachment_name: string;
  summary: { vendedor: string; filial: string; valor: string; produto: string };
  situacao: string;
  situacao_rotulo: string;
  evidencia: string | null;
  ja_enviada?: { em: string; status: string };
};

export type Carrinho = {
  itens: ItemCarrinho[];
  resumo: { total: number; prontas: number; paradas_detalhe: { situacao: string; rotulo: string; quantas: number }[] };
  removidos_por_ja_contestada: number;
  removidos_por_nao: number;
  balanco: Balanco;
  janela: Janela;
  pode_enviar: boolean;
  lote_envio: number;
};

export type LinhaConferencia = { id: number; situacao: string; situacao_rotulo: string; vendedor: string; filial: string; valor: string };
export type Conferencia = { total: number; prontas: number[]; itens: LinhaConferencia[]; lote: number; trava: Trava; lojas: { filial: string; faltam: number; travada: boolean }[] };
export type RespostaEnvio = { criadas: number[]; ignoradas: { id: number; motivo: string; motivo_rotulo: string }[]; enviadas: number; trava?: Trava };

export type Contestacao = {
  id: number;
  status: string;
  status_rotulo: string;
  pagamento: string;
  pagamento_rotulo: string;
  modo_aprovacao: string;
  modo_aprovacao_rotulo: string;
  motivo: string;
  criada_em: string | null;
  atualizada_em: string | null;
  solicitante: Pessoa;
  venda: VendaBasica;
  anexo_errado: boolean;
  tem_anexo: boolean;
  parecer: string;
  analisada_por: Pessoa;
  analisada_em: string | null;
  aguardando_gerente: boolean;
  de_acordo_meu: boolean;
  valor_editado: boolean;
  valor_original: number | null;
  no_carrinho?: string | null;
};

export type HistoricoItem = {
  id: number;
  acao: string;
  acao_rotulo: string;
  pessoa: Pessoa;
  observacao: string;
  em: string | null;
  contestacao: number | null;
  venda: VendaBasica | null;
  pelo_carrinho: boolean;
};

export type ContestacaoDetalhe = Contestacao & {
  preenchido_por: Pessoa;
  enviado_por: Pessoa;
  anexo: string | null;
  anexo_nome: string | null;
  anexo_parecer: string | null;
  anexo_parecer_nome: string | null;
  confirmada_por: Pessoa;
  confirmada_em: string | null;
  observacao_confirmacao: string;
  paga_em: string | null;
  historico: HistoricoItem[];
  sou_o_cn: boolean;
  acoes: { analisar: boolean; pagar: boolean; passar_para_pagamento: boolean; anexo_errado: boolean; editar_valor: boolean; na_fila_do_gestor: boolean };
  caminho_web: string;
};

export type Minhas = { resultados: Contestacao[]; so_cn: boolean; status: string; filtros: Opcao[]; pode_gerenciar: boolean };

export const contestacao = {
  async resumo() {
    const { data } = await api.get<Resumo>(`${B}/`, { timeout: 60000 });
    return data;
  },
  async vendas(f: FiltroVendas, pagina: number) {
    const params = { ...f, sem_resposta: f.sem_resposta ? '1' : undefined, antigas: f.antigas ? '1' : undefined, pagina };
    const { data } = await api.get<PaginaVendas>(`${B}/vendas/`, { params, timeout: 60000 });
    return data;
  },
  async venda(id: number) {
    const { data } = await api.get<Venda>(`${B}/vendas/${id}/`);
    return data;
  },
  /** Sim: motivo e/ou evidência (a foto/arquivo sobe agora, um por vez). */
  async sim(id: number, campos: { motivo?: string; evidencia?: Arquivo | null; substituirNao?: boolean }) {
    const corpo = new FormData();
    if (campos.motivo) corpo.append('motivo', campos.motivo);
    if (campos.substituirNao) corpo.append('substituir_nao', '1');
    // React Native aceita {uri, name, type} no FormData.
    if (campos.evidencia) corpo.append('evidencia', { uri: campos.evidencia.uri, name: campos.evidencia.nome, type: campos.evidencia.tipo } as unknown as Blob);
    const { data } = await api.post<{ situacao: string; situacao_rotulo: string }>(`${B}/vendas/${id}/sim/`, corpo, MULTIPART);
    return data;
  },
  async nao(id: number, justificativa: string) {
    const { data } = await api.post(`${B}/vendas/${id}/nao/`, { justificativa });
    return data;
  },
  async desfazerNao(id: number) {
    const { data } = await api.post(`${B}/vendas/${id}/nao/desfazer/`);
    return data;
  },
  async deAcordoNoNao(id: number, acao: 'de_acordo' | 'discorda', motivo = '') {
    const { data } = await api.post<{ mensagem: string }>(`${B}/vendas/${id}/nao/de-acordo/`, { acao, motivo });
    return data;
  },
  async manterNao(id: number, resposta: string) {
    const { data } = await api.post<{ mensagem: string }>(`${B}/vendas/${id}/nao/manter/`, { resposta });
    return data;
  },
  async carrinho() {
    const { data } = await api.get<Carrinho>(`${B}/carrinho/`, { timeout: 60000 });
    return data;
  },
  async conferir(opcoes: { ids?: number[]; loja?: boolean }) {
    const { data } = await api.post<Conferencia>(`${B}/carrinho/conferir/`, opcoes, { timeout: 60000 });
    return data;
  },
  async enviar(ids: number[]) {
    const { data } = await api.post<RespostaEnvio>(`${B}/carrinho/enviar/`, { ids }, { timeout: 60000 });
    return data;
  },
  async remover(id: number) {
    const { data } = await api.post(`${B}/carrinho/remover/`, { id });
    return data;
  },
  async limpar() {
    const { data } = await api.post(`${B}/carrinho/limpar/`);
    return data;
  },
  async minhas(status: string) {
    const { data } = await api.get<Minhas>(`${B}/minhas/`, { params: { status } });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<ContestacaoDetalhe>(`${B}/contestacoes/${id}/`);
    return data;
  },
  async deAcordoNoParecer(id: number, acao: 'confirmar' | 'negar', observacao: string) {
    const { data } = await api.post<{ mensagem: string }>(`${B}/contestacoes/${id}/de-acordo/`, { acao, observacao });
    return data;
  },
};

// ── Gestão ──────────────────────────────────────────────────────────────────

export type Metrica = { linhas: number; setores: number };
export type Gestao = {
  status: string;
  filtros: Opcao[];
  mes_aberto: string;
  filial: string;
  setor: string;
  antigas: boolean;
  antigas_conta: number;
  ultima_sincronizacao: string | null;
  filiais: string[];
  metricas: Record<'pending' | 'awaiting_manager' | 'confirmed' | 'rejected' | 'denied' | 'todas', Metrica>;
  com_cartoes: boolean;
  cartoes: { filial: string; total: number; primeira: string | null; prazo: string | null; restante: string; expirado: boolean }[];
  lojas_sem_envio: string[];
  resultados: Contestacao[];
  carrinho_total: number;
  pode_atribuir_globais: boolean;
  pode_liberar_setor: boolean;
};
export type FiltroGestao = { status: string; setor?: string; filial?: string; opened_month?: string; antigas?: boolean };

export type Decisao = 'approved' | 'approved_and_contested' | 'rejected';
export type ItemCarrinhoGestor = {
  id: number;
  decisao: Decisao;
  decisao_rotulo: string;
  observacao: string;
  pendente: boolean;
  status: string;
  vendedor: string;
  filial: string;
  pilar: string;
  receita: string;
  cliente: string;
  data_venda: string;
};
export type CarrinhoGestor = {
  itens: ItemCarrinhoGestor[];
  conta: Record<Decisao, number>;
  total: number;
  decisoes: Opcao[];
  ignoradas?: number[];
  aplicadas?: { id: number; decisao: Decisao }[];
  falhas?: { id: number; motivo: string; ficou?: boolean }[];
};

export type LinhaPainel = { nome: string; total: number; aceitos: number; recusados: number; poderiam_ser_contestadas: number };
export type Dashboard = {
  mes: string;
  mes_rotulo: string;
  total_na_base: number;
  receita_na_base: number;
  total_enviado: number;
  total_aceito: number;
  total_recusado: number;
  total_pendente: number;
  receita_contestada: number;
  receita_aceita: number;
  taxa_aprovacao: number;
  por_pilar: LinhaPainel[];
  por_filial: LinhaPainel[];
  por_status: { status: string; rotulo: string; total: number }[];
  tempo_analise: string;
  tempo_gerente: string;
  tempo_pagamento: string;
  exportacoes: { tipo: string; rotulo: string }[];
};

export type FiltroHistorico = { acao?: string; contestacao?: string; numero_venda?: string; vendedor?: string; q?: string };

export const contestacaoGestao = {
  async lista(f: FiltroGestao) {
    const params = { ...f, antigas: f.antigas ? '1' : undefined };
    const { data } = await api.get<Gestao>(`${G}/`, { params, timeout: 60000 });
    return data;
  },
  async analisar(id: number, acao: 'aprovar' | 'aprovar-e-contestar' | 'rejeitar', observacao: string, anexo?: Arquivo | null) {
    const corpo = new FormData();
    corpo.append('observacao', observacao);
    if (anexo) corpo.append('anexo', { uri: anexo.uri, name: anexo.nome, type: anexo.tipo } as unknown as Blob);
    const { data } = await api.post<{ mensagem: string }>(`${G}/contestacoes/${id}/${acao}/`, corpo, MULTIPART);
    return data;
  },
  async pagar(id: number) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/contestacoes/${id}/pagar/`);
    return data;
  },
  async pagarLote(ids: number[]) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/pagar-lote/`, { ids });
    return data;
  },
  async passarParaPagamento(id: number, observacao: string) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/contestacoes/${id}/passar-para-pagamento/`, { observacao });
    return data;
  },
  async anexoErrado(id: number, valor: boolean) {
    const { data } = await api.post(`${G}/contestacoes/${id}/anexo-errado/`, { valor });
    return data;
  },
  async editarValor(id: number, valor: string) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/contestacoes/${id}/valor/`, { valor });
    return data;
  },
  async reiniciarLoja(setor: string) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/reiniciar-loja/`, { setor });
    return data;
  },
  async carrinho() {
    const { data } = await api.get<CarrinhoGestor>(`${G}/carrinho/`);
    return data;
  },
  async carrinhoSalvar(ids: number[], decisao: Decisao, observacao?: string) {
    const { data } = await api.post<CarrinhoGestor>(`${G}/carrinho/salvar/`, { ids, decisao, ...(observacao != null ? { observacao } : {}) });
    return data;
  },
  async carrinhoObservacao(id: number, observacao: string) {
    const { data } = await api.post<CarrinhoGestor>(`${G}/carrinho/observacao/`, { id, observacao });
    return data;
  },
  async carrinhoRemover(ids: number[], todos = false) {
    const { data } = await api.post<CarrinhoGestor>(`${G}/carrinho/remover/`, { ids, todos });
    return data;
  },
  async carrinhoAplicar(observacaoPadrao: string, ids?: number[]) {
    const { data } = await api.post<CarrinhoGestor>(`${G}/carrinho/aplicar/`, { observacao_padrao: observacaoPadrao, ...(ids?.length ? { ids } : {}) }, { timeout: 120000 });
    return data;
  },
  async dashboard(mes: string) {
    const { data } = await api.get<Dashboard>(`${G}/dashboard/`, { params: { month: mes || undefined }, timeout: 90000 });
    return data;
  },
  /** O CSV da web (com o mês da tela), como texto, para o compartilhar do aparelho. */
  async exportar(tipo: string, mes: string) {
    const resposta = await api.get<string>(`${G}/exportar/${tipo}/`, { params: { month: mes || undefined }, responseType: 'text', timeout: 120000 });
    const disposicao = String(resposta.headers['content-disposition'] ?? '');
    const nome = /filename="?([^";]+)"?/.exec(disposicao)?.[1] ?? `contestacao_${tipo}.csv`;
    return { conteudo: resposta.data, nome };
  },
  async historico(f: FiltroHistorico) {
    const { data } = await api.get<{ resultados: HistoricoItem[]; acoes: Opcao[] }>(`${G}/historico/`, { params: f, timeout: 60000 });
    return data;
  },
  async sincronizar(soAtualizar: boolean) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/sincronizar/`, { so_atualizar: soAtualizar }, { timeout: 180000 });
    return data;
  },
};
