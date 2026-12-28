/**
 * Módulo Financeiro (/api/mobile/v1/m/financeiro/): o /financeiro/ do portal no celular.
 * Gravar passa sempre pela view da web no servidor (mesma regra, mesmo LogFinanceiro).
 */
import { api } from '../api';
import type { Pagina } from '../tipos';

const BASE = '/m/financeiro';

export type TipoTitulo = 'PAGAR' | 'RECEBER';
export type Loja = { id: number; nome: string };
export type Opcao = { valor: string; rotulo: string };

export type ItemMenu = { chave: string; rotulo: string; icone: string; rota: string | null; caminho_web: string };
export type GrupoMenu = { titulo: string | null; itens: ItemMenu[] };

export type Soma = { valor: number; n: number };
export type Resumo = { vencidos: Soma; hoje: Soma; semana: Soma; total: Soma };

export type RegistroLog = {
  id: number;
  quando: string | null;
  usuario: string;
  setor: string | null;
  acao: string;
  acao_nome: string;
  area: string;
  descricao: string;
  valor: number | null;
  loja: string | null;
  objeto: { tipo: string; id: string } | null;
  antes: Record<string, unknown> | null;
  depois: Record<string, unknown> | null;
  ip: string | null;
  dispositivo: string | null;
  rota: string | null;
};

export type TituloResumo = {
  id: number;
  /** Nº do lançamento (as parcelas de um lançamento dividem o mesmo número). */
  numero: number | null;
  tipo: TipoTitulo;
  descricao: string;
  pessoa_nome: string | null;
  pessoa_documento: string | null;
  numero_documento: string | null;
  loja: Loja | null;
  plano: { id: number; codigo: string; nome: string } | null;
  vencimento: string;
  emissao: string | null;
  competencia: string | null;
  valor: number;
  valor_baixado: number;
  saldo: number;
  status: 'ABERTO' | 'PARCIAL' | 'QUITADO' | 'CANCELADO' | 'VENCIDO';
  status_nome: string;
  parcela: number;
  parcelas: number;
  rotulo_parcela: string | null;
  forma: string | null;
  forma_nome: string | null;
  origem: string;
  tem_anexo: boolean;
  /** Loja digitada à mão no rateio vem com id nulo e o nome digitado. */
  rateios: { loja: { id: number | null; nome: string }; valor: number }[];
};

export type Painel = {
  menu: GrupoMenu[];
  hoje: string;
  e_superadmin: boolean;
  somente: 'fechamento' | 'piscofins' | null;
  pagar?: Resumo | null;
  receber?: Resumo | null;
  proximos?: TituloResumo[];
  contas?: { id: number; nome: string; loja: Loja | null; saldo: number }[] | null;
  saldo_total?: number | null;
  extrato_pendente?: number | null;
  cartoes_pendentes?: number | null;
  ultimos?: RegistroLog[] | null;
};

export type Opcoes = {
  lojas: Loja[];
  /** Linhas do rateio: as lojas e, para quem vê todas, a sede administrativa no topo e todos os setores do portal. */
  lojas_rateio?: (Loja & { grupo?: 'Sede' | 'Lojas' | 'Setores' })[];
  /** "Outra loja (digitar)…" no rateio (rateio_loja=outra + rateio_outra=<nome>). */
  rateio_outra_loja?: boolean;
  /** Filtro "Loja / setor" da lista: os setores (não lojas), só para quem vê todas. */
  setores_filtro?: Loja[];
  /** Filtro "Forma de pagamento" (com "Sem forma informada"). */
  formas_filtro?: Opcao[];
  /** "Recorrente" ao lançar conta a pagar. */
  pode_recorrente?: boolean;
  loja_obrigatoria: boolean;
  contas: { id: number; nome: string; loja: string | null }[];
  planos: { id: number; nome: string }[];
  planos_filtro: { id: number; nome: string; analitica: boolean }[];
  formas: Opcao[];
  intervalos: Opcao[];
  situacoes: Opcao[];
  hoje: string;
};

export type FiltroTitulos = { tipo?: TipoTitulo; situacao?: string; q?: string; loja?: number; de?: string; ate?: string; plano?: number; forma?: string };

export type PaginaTitulos = Pagina<TituloResumo> & {
  totais: { valor: number; baixado: number; saldo: number; n: number };
  pode_lancar: boolean;
  pode_baixar: boolean;
};

export type BaixaItem = {
  id: number;
  data: string;
  valor: number;
  juros: number;
  multa: number;
  desconto: number;
  total: number;
  conta: { id: number; nome: string } | null;
  forma: string;
  forma_nome: string;
  observacao: string | null;
  comprovante: string | null;
  comprovante_nome: string | null;
  por: string | null;
  em: string | null;
  estornada: boolean;
  estornada_por: string | null;
  estornada_em: string | null;
  motivo_estorno: string | null;
  titulo?: { id: number; descricao: string; pessoa_nome: string | null; loja: Loja | null; tipo: TipoTitulo; rotulo_parcela: string | null };
};

export type Titulo = TituloResumo & {
  codigo_barras: string | null;
  pix_favorecido: string | null;
  observacao: string | null;
  origem_nome: string;
  nota: { numero: number } | null;
  nota_fiscal_id: number | null;
  conta_prevista: { id: number; nome: string } | null;
  anexo: string | null;
  anexo_nome: string | null;
  cancelado: { por: string | null; em: string | null; motivo: string } | null;
  baixas: BaixaItem[];
  irmaos: TituloResumo[];
  historico: RegistroLog[] | null;
  pode: { editar: boolean; ratear: boolean; ratear_parcelas: boolean; baixar: boolean; estornar: boolean; cancelar: boolean; excluir: boolean };
  caminho_web: string;
};

export type Arquivo = { uri: string; nome: string; tipo: string };

/** Resposta das ações (o que a tela da web diria). */
export type Feito = { mensagem: string; avisos: string[]; ids?: number[]; erros?: string[] };

export type CorpoForm = Record<string, string | number | boolean | (string | number)[] | null | undefined>;

function formulario(corpo: CorpoForm, arquivos: Record<string, Arquivo | null | undefined>) {
  const dados = new FormData();
  for (const [chave, valor] of Object.entries(corpo)) {
    if (valor == null) continue;
    if (Array.isArray(valor)) valor.forEach((v) => dados.append(chave, String(v)));
    else dados.append(chave, typeof valor === 'boolean' ? (valor ? '1' : '') : String(valor));
  }
  for (const [chave, a] of Object.entries(arquivos)) {
    // React Native aceita {uri, name, type} no FormData.
    if (a) dados.append(chave, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
  }
  return dados;
}

async function enviar(caminho: string, corpo: CorpoForm = {}, arquivos: Record<string, Arquivo | null | undefined> = {}) {
  const temArquivo = Object.values(arquivos).some(Boolean);
  const { data } = temArquivo
    ? await api.post<Feito>(caminho, formulario(corpo, arquivos), { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 })
    : await api.post<Feito>(caminho, corpo);
  return data;
}

export type PaginaBaixas = {
  resultados: BaixaItem[];
  filtro: Record<string, string>;
  total: number;
  total_juros: number;
  total_desconto: number;
  limitado: boolean;
  pode_estornar: boolean;
};

export type Caixa = {
  lojas: Loja[];
  loja: Loja | null;
  blocos: { chave: string; tipo?: TipoTitulo; titulo: string; valor: number | null; numero: string; detalhe: string; alerta: boolean; caminho_web?: string }[];
};

export type ContaBanco = {
  id: number;
  nome: string;
  tipo: string;
  tipo_nome: string;
  banco: string | null;
  agencia: string | null;
  numero: string | null;
  titular: string | null;
  chave_pix: string | null;
  loja: Loja | null;
  ativa: boolean;
  saldo: number | null;
  pendentes: number | null;
  saldo_inicial: number;
  data_saldo_inicial: string;
  /** Último "Ajuste manual de saldo" valendo: a conta aparece como "Ajustado à mão". */
  ajuste_manual: { id: number; data: string; valor: number; descricao: string; por: string | null; em: string | null } | null;
};

export type Bancos = { contas: ContaBanco[]; saldo_total: number; qtd_ajustadas?: number; pode_editar: boolean; pode_lancar: boolean; planos: { id: number; nome: string }[] };

export type Movimento = {
  id: number;
  data: string;
  valor: number;
  descricao: string;
  origem: string;
  origem_nome: string;
  estornado: boolean;
  conciliado: boolean;
  saldo: number;
  plano: string | null;
  titulo_id: number | null;
  por: string | null;
  estornavel: boolean;
};

export type Extrato = {
  conta: ContaBanco;
  de: string;
  ate: string;
  saldo_anterior: number;
  saldo_final: number;
  entradas: number;
  saidas: number;
  movimentos: Movimento[];
  destinos: { id: number; nome: string }[];
  pode_lancar: boolean;
};

export type ContaPlano = { id: number; codigo: string; nome: string; tipo: string; tipo_nome: string; analitica: boolean; ativa: boolean; descricao: string | null; nivel: number; titulos: number };

export type PaginaAuditoria = Pagina<RegistroLog> & { acoes?: Opcao[]; areas?: Opcao[] };

export type ValoresFechamento = {
  entradas: number;
  sangrias: number;
  caixa_fisico: number | null;
  agoracred: number;
  renova_allied_qtd: number;
  renova_vini_valor: number;
  renova_vini_qtd: number;
  observacao: string | null;
  bloqueado: boolean;
  bloqueado_por: string | null;
  bloqueado_em: string | null;
  atualizado_por: string | null;
  atualizado_em: string | null;
};

export type SangriaDoDia = { id: number; valor: number; categoria: string; descricao: string; favorecido: string | null; conferida: boolean };

/** O que a área de Sangrias registrou no dia e o saldo em caixa da loja. */
export type MovimentoFechamento = {
  /** null: nenhuma registrada (aí vale o digitado). */
  sangrias_registradas: number | null;
  sangrias: SangriaDoDia[];
  depositos: number;
  lista_depositos: SangriaDoDia[];
  saldo: number | null;
  saldo_dia: string | null;
};

export type LinhaFechamento = {
  loja: Loja;
  fechamento: ValoresFechamento | null;
  estado: 'futuro' | 'aberto' | 'vencido' | 'bloqueado';
  prazo: string | null;
  sugestao: Partial<Record<'entradas' | 'sangrias' | 'caixa_fisico' | 'agoracred' | 'renova_allied_qtd' | 'renova_vini_valor' | 'renova_vini_qtd', number | null>>;
  pode_alterar: boolean;
  /** Ausente em servidor anterior a 28/12/2026. */
  movimento?: MovimentoFechamento;
};

export type Fechamento = {
  data: string;
  hoje: string;
  anterior: string;
  seguinte: string | null;
  papel: string | null;
  pode_editar: boolean;
  linhas: LinhaFechamento[];
  preenchidos: number;
  bloqueados: number;
  prazo: string | null;
  estado_dia: string;
  travar_apos_prazo: boolean;
  hora_limite: string;
  e_superadmin: boolean;
  historico?: (ValoresFechamento & { data: string })[];
};

export type ConfigNFe = { ligado: boolean; ambiente: string; producao: boolean; ambiente_nome: string };

export type NotaResumo = {
  id: number;
  numero: number | null;
  serie: number | null;
  chave: string | null;
  status: string;
  status_nome: string;
  tipo_operacao: string;
  rotulo_tipo: string;
  devolucao: boolean;
  origem: string;
  origem_nome: string;
  dest_nome: string;
  dest_documento: string | null;
  natureza: string;
  valor_total: number;
  emitida_em: string | null;
  criado_em: string | null;
  ambiente: string;
  loja: Loja | null;
  nosso: string | null;
  so_resumo: boolean;
  lancada: boolean | null;
};

export type PaginaNotas = Pagina<NotaResumo> & {
  contagem?: { valor: string; rotulo: string; n: number }[];
  total_geral?: number;
  origens?: Opcao[];
  config?: ConfigNFe;
  pode_emitir?: boolean;
  tem_emitente?: boolean;
  e_superadmin?: boolean;
  sefaz_competencia?: string;
  sefaz_pendentes?: number;
};

export type PreviaLancamento = {
  tipo: TipoTitulo;
  descricao: string;
  pessoa_nome: string;
  pessoa_documento: string;
  numero_documento: string;
  emissao: string | null;
  competencia: string | null;
  vencimento: string | null;
  valor: number;
  loja: number | null;
  forma: string | null;
  plano: number | null;
  conta_prevista: number | null;
  parcelas: { numero: string; vencimento: string; valor: number }[];
};

export type Nota = NotaResumo & {
  finalidade: string;
  finalidade_nome: string;
  chave_referenciada: string | null;
  cstat: string | null;
  motivo: string | null;
  protocolo: string | null;
  autorizada_em: string | null;
  cancelada_em: string | null;
  pode_cancelar_ate: string | null;
  emitente: { nome: string; cnpj: string } | null;
  dest: { nome: string; documento: string; ie: string | null; endereco: string; municipio: string | null; email: string | null; telefone: string | null };
  totais: Record<'produtos' | 'desconto' | 'frete' | 'icms' | 'pis' | 'cofins' | 'total', number>;
  info_complementar: string | null;
  itens: { ordem: number; codigo: string; descricao: string; ncm: string; cfop: string; unidade: string; quantidade: number; valor_unitario: number; valor_desconto: number; valor_total: number; cst_icms: string; aliquota_icms: number; valor_icms: number }[];
  problemas: string[];
  eventos: { id: number; tipo: string; tipo_nome: string; sequencia: number; texto: string; sucesso: boolean; cstat: string | null; motivo: string | null; protocolo: string | null; por: string | null; em: string | null }[];
  historico: { quando: string; operacao: string; cstat: string; motivo: string }[];
  titulos: TituloResumo[];
  titulos_tipo: TipoTitulo;
  titulos_area: string;
  danfe: string | null;
  danfe_previa: boolean;
  xml: string | null;
  config: ConfigNFe;
  pode: { enviar: boolean; enviar_motivo: string | null; consultar: boolean; cancelar: boolean; corrigir: boolean; excluir: boolean; editar: boolean; lancar: boolean; devolver: boolean; copiar: boolean };
  previa_lancamento: PreviaLancamento | null;
  caminho_web: string;
};

export type ImportacaoXml = {
  resultados: { arquivo: string; situacao: string; erro?: string; id?: number; rotulo?: string; avisos?: string[] }[];
  conta: Record<'importada' | 'completada' | 'repetida' | 'cancelada' | 'erro', number>;
};

export type FiltroNotas = { status?: string; tipo?: string; origem?: string; q?: string };

/** "Vendas: Agora Cred e Renova" em Contas a receber (/financeiro/receber/vendas/, 16/12/2026). */
export type TipoVendaReceber = 'AGORACRED' | 'RENOVA_VINI' | 'RENOVA_ALIED';
export type FiltroVendasReceber = { de?: string; ate?: string; tipo?: TipoVendaReceber | ''; loja?: string; titulo?: '' | 'com' | 'sem'; q?: string };
export type VendaReceber = {
  chave: string;
  tipo: TipoVendaReceber;
  rotulo: string;
  numero_rotulo: string;
  numero: string | null;
  valor: number;
  aparelho: string | null;
  excluida: boolean;
  venda: { id: number; data: string; cliente: string | null; cpf: string | null; loja: string | null; vendedor: string | null; abre: boolean };
  titulo: { id: number; descricao: string; status: string; status_nome: string; vencimento: string | null; valor: number; abre: boolean } | null;
  /** A conta a receber preenchida, na tela do portal (null: já tem título, foi excluída no D-1 ou sem receber.editar). */
  lancar: string | null;
};
export type PaginaVendasReceber = {
  filtro: Required<FiltroVendasReceber>;
  tipos: { valor: TipoVendaReceber; rotulo: string; numero: string }[];
  lojas: { valor: string; rotulo: string }[];
  totais: { n: number; valor: number; sem_titulo: number; n_sem_titulo: number; tipos: { tipo: TipoVendaReceber; rotulo: string; n: number; valor: number }[] };
  resultados: VendaReceber[];
  pagina: number;
  total: number;
  tem_mais: boolean;
  pode_lancar: boolean;
  excel: string;
  url_web: string;
};

export const financeiro = {
  async vendasReceber(f: FiltroVendasReceber, pagina: number) {
    const params = Object.fromEntries(Object.entries({ ...f, pagina }).filter(([, v]) => v !== '' && v !== undefined));
    const { data } = await api.get<PaginaVendasReceber>(`${BASE}/receber/vendas/`, { params });
    return data;
  },
  async painel() {
    const { data } = await api.get<Painel>(`${BASE}/`);
    return data;
  },
  async opcoes(tipo?: TipoTitulo) {
    const { data } = await api.get<Opcoes>(`${BASE}/opcoes/`, { params: tipo ? { tipo } : undefined });
    return data;
  },
  async titulos(f: FiltroTitulos, pagina: number) {
    const { data } = await api.get<PaginaTitulos>(`${BASE}/titulos/`, { params: { ...f, pagina } });
    return data;
  },
  /** Link (assinado, poucos minutos) do Excel da lista com os mesmos filtros (botão Exportar da web). */
  async linkExportacao(f: FiltroTitulos) {
    const { data } = await api.get<{ url: string; nome: string }>(`${BASE}/titulos/exportar/`, { params: f });
    return data;
  },
  async titulo(id: number) {
    const { data } = await api.get<Titulo>(`${BASE}/titulos/${id}/`);
    return data;
  },
  novoTitulo: (corpo: CorpoForm, anexo?: Arquivo | null) => enviar(`${BASE}/titulos/novo/`, corpo, { anexo }),
  editarTitulo: (id: number, corpo: CorpoForm, anexo?: Arquivo | null) => enviar(`${BASE}/titulos/${id}/editar/`, corpo, { anexo }),
  ratear: (id: number, corpo: CorpoForm) => enviar(`${BASE}/titulos/${id}/ratear/`, corpo),
  cancelar: (id: number, motivo: string) => enviar(`${BASE}/titulos/${id}/cancelar/`, { motivo }),
  excluir: (id: number) => enviar(`${BASE}/titulos/${id}/excluir/`),
  baixar: (id: number, corpo: CorpoForm, comprovante?: Arquivo | null) => enviar(`${BASE}/titulos/${id}/baixar/`, corpo, { comprovante }),
  baixarLote: (corpo: CorpoForm) => enviar(`${BASE}/titulos/baixar-lote/`, corpo),
  /** Link (assinado) do Excel de /financeiro/pagas/ ou /recebidas/ com os filtros da tela (08/12/2026). */
  async linkExportacaoBaixas(tipo: TipoTitulo, f: Record<string, string | undefined>) {
    const { data } = await api.get<{ url: string; nome: string }>(`${BASE}/baixas/exportar/`, { params: { ...f, tipo } });
    return data;
  },
  async baixas(tipo: TipoTitulo, f: Record<string, string | undefined>) {
    const { data } = await api.get<PaginaBaixas>(`${BASE}/baixas/`, { params: { tipo, ...f } });
    return data;
  },
  editarBaixa: (id: number, corpo: CorpoForm, comprovante?: Arquivo | null) => enviar(`${BASE}/baixas/${id}/editar/`, corpo, { comprovante }),
  estornarBaixa: (id: number, motivo: string) => enviar(`${BASE}/baixas/${id}/estornar/`, { motivo }),
  async caixa(loja?: number) {
    const { data } = await api.get<Caixa>(`${BASE}/caixa/`, { params: loja ? { loja } : undefined });
    return data;
  },
  async bancos() {
    const { data } = await api.get<Bancos>(`${BASE}/bancos/`);
    return data;
  },
  async extrato(id: number, f: { de?: string; ate?: string; estornados?: string }) {
    const { data } = await api.get<Extrato>(`${BASE}/bancos/${id}/`, { params: f });
    return data;
  },
  avulso: (id: number, corpo: CorpoForm) => enviar(`${BASE}/bancos/${id}/avulso/`, corpo),
  transferir: (id: number, corpo: CorpoForm) => enviar(`${BASE}/bancos/${id}/transferir/`, corpo),
  /** "Ajustar saldo": {saldo, data, motivo} — a diferença vira "Ajuste manual de saldo" (estornável). */
  ajustarSaldo: (id: number, corpo: CorpoForm) => enviar(`${BASE}/bancos/${id}/saldo/`, corpo),
  estornarMovimento: (id: number, motivo: string) => enviar(`${BASE}/bancos/movimento/${id}/estornar/`, { motivo }),
  async plano() {
    const { data } = await api.get<{ contas: ContaPlano[]; pode_editar: boolean }>(`${BASE}/plano/`);
    return data;
  },
  salvarPlano: (id: number | null, corpo: CorpoForm) => enviar(id ? `${BASE}/plano/${id}/` : `${BASE}/plano/nova/`, corpo),
  ativarPlano: (id: number) => enviar(`${BASE}/plano/${id}/ativar/`),
  async auditoria(f: { q?: string; area?: string; acao?: string }, pagina: number) {
    const { data } = await api.get<PaginaAuditoria>(`${BASE}/auditoria/`, { params: { ...f, pagina } });
    return data;
  },
  async fechamento(dia?: string) {
    const { data } = await api.get<Fechamento>(`${BASE}/fechamento/`, { params: dia ? { data: dia } : undefined });
    return data;
  },
  salvarFechamento: (corpo: CorpoForm) => enviar(`${BASE}/fechamento/salvar/`, corpo),
  bloquearFechamento: (corpo: CorpoForm) => enviar(`${BASE}/fechamento/bloquear/`, corpo),
  async notas(f: FiltroNotas, pagina: number) {
    const { data } = await api.get<PaginaNotas>(`${BASE}/notas/`, { params: { ...f, pagina } });
    return data;
  },
  async nota(id: number) {
    const { data } = await api.get<Nota>(`${BASE}/notas/${id}/`);
    return data;
  },
  /** Só depois da confirmação na tela: o servidor exige confirmacao=EMITIR. */
  enviarNota: (id: number) => enviar(`${BASE}/notas/${id}/enviar/`, { confirmacao: 'EMITIR' }),
  consultarNota: (id: number) => enviar(`${BASE}/notas/${id}/consultar/`),
  cancelarNota: (id: number, justificativa: string) => enviar(`${BASE}/notas/${id}/cancelar/`, { justificativa, confirmacao: 'CANCELAR' }),
  corrigirNota: (id: number, correcao: string) => enviar(`${BASE}/notas/${id}/correcao/`, { correcao }),
  excluirNota: (id: number) => enviar(`${BASE}/notas/${id}/excluir/`),
  lancarNota: (id: number, corpo: CorpoForm, anexo?: Arquivo | null) => enviar(`${BASE}/notas/${id}/lancar/`, corpo, { anexo }),
  async importarXml(arquivos: Arquivo[]) {
    const dados = new FormData();
    arquivos.forEach((a) => dados.append('xml', { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob));
    const { data } = await api.post<ImportacaoXml>(`${BASE}/notas/importar-xml/`, dados, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000 });
    return data;
  },
  importarSefaz: (competencia: string) => enviar(`${BASE}/notas/importar-sefaz/`, { competencia }),
};
