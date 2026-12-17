/**
 * Módulo Cartões: o /cartoes/ do portal (cartões corporativos, gastos com a IA do comprovante, fatura Itaú
 * e quem cuida dos cartões). API em api_mobile/modulos/cartoes*.py; toda gravação roda a view da web.
 */
import { api } from '../api';

const BASE = '/m/cartoes';
const LONGO = 180000; // a IA insiste em rodadas e a fatura tem dezenas de páginas

export type Pessoa = { id: number; nome: string; setor: string | null };
export type Opcao = { valor: string; rotulo: string };
export type Atalho = { rotulo: string; de: string; ate: string };
export type Periodo = { de: string | null; ate: string | null };

export type CartaoResumo = {
  id: number;
  titulo: string;
  apelido: string;
  first4: string;
  last4: string;
  numero: string;
  bandeira: string;
  bandeira_nome: string;
  validade: string;
  validade_mes: number;
  validade_ano: number;
  ativo: boolean;
  responsavel: Pessoa | null;
  total?: number;
  gastos?: number;
  fatia?: number;
  sem_comprovante?: number;
};

export type FiltroPainel = { de?: string; ate?: string; responsavel?: number | null; bandeira?: string; situacao?: '' | 'ativos' | 'inativos'; q?: string };

export type Painel = {
  pode_gerir: boolean;
  is_superadmin: boolean;
  tem_fatura_lida: boolean;
  periodo: Periodo;
  atalhos: Atalho[];
  resumo: { total: number; quantidade: number; ticket_medio: number; sem_comprovante: number; cartoes_ativos: number; cartoes: number };
  cartoes: CartaoResumo[];
  por_categoria: { categoria: string; total: number; n: number; fatia: number }[];
  ultimos: { id: number; cartao: { id: number; titulo: string; last4: string }; data: string; valor: number; estabelecimento: string; descricao: string; categoria: string; lancado_por: string | null }[];
  filtros: { responsaveis: { id: number; nome: string }[]; bandeiras: Opcao[] };
};

export type Opcoes = { pessoas: Pessoa[]; bandeiras: Opcao[]; categorias: string[]; parcelas_max: number; ano_atual: number; hoje: string };

export type Comprovante = { id: number; nome: string; pdf: boolean; url: string };
/** `mercadinho`: compra misturada (16/12/2026) — false = não é do Mercadinho; sem a marca, é. */
export type ItemCompra = { produto: string; quantidade: number; valor_unitario: number; valor_total: number; mercadinho?: boolean };

/** As duas partes de um gasto do Mercadinho que veio com outras coisas (somam o valor do gasto). */
export type Separacao = { mercadinho: number; outros: number; n_mercadinho: number; n_outros: number };

export type Gasto = {
  id: number;
  data: string;
  valor: number;
  parcelas: number;
  parcelas_texto: string;
  estabelecimento: string;
  documento: string;
  categoria: string;
  descricao: string;
  mercadinho: boolean;
  /** As compras do Mercadinho que este gasto atende (foto do dia: C$ e a conversão). */
  resgates?: { id: number; comprador: string; premio: string; confiancas: number; valor_reais: number }[];
  origem: string;
  lancado_por: string | null;
  criado_em: string | null;
  chamado: { id: number; status: string; status_nome: string } | null;
  comprovantes: Comprovante[];
  foto: string | null;
  itens: ItemCompra[];
  separacao?: Separacao | null;
  /** Gasto do Mercadinho com itens: dá para marcar o que não é dele depois de lançado. */
  pode_separar?: boolean;
  comprovante_perdido: string | null;
};

export type Historico = { id: number; evento: string; evento_nome: string; anterior: string | null; novo: string | null; motivo: string; por: string | null; em: string | null };

export type Extrato = {
  cartao: CartaoResumo;
  pode_gerir: boolean;
  is_superadmin: boolean;
  periodo: Periodo;
  atalhos: Atalho[];
  resumo: { total: number; quantidade: number; ticket_medio: number; sem_comprovante: number; sem_chamado: number };
  por_categoria: { categoria: string; total: number; fatia: number }[];
  por_mes: { mes: string; total: number; altura: number }[];
  gastos: Gasto[];
  cortado: boolean;
  ultima_conciliacao: boolean;
  historico: Historico[];
};

export type Feito = { mensagem: string; avisos: string[] };

export type NovoCartao = { apelido: string; first4: string; last4: string; responsavel: number | null; bandeira: string; validade_mes: string; validade_ano: string };

/** Arquivo escolhido no celular (câmera, galeria ou arquivo). */
export type ArquivoLocal = { uri: string; nome: string; tipo: string };

export type LeituraIA = {
  error?: string;
  valor?: string | number | null;
  estabelecimento?: string;
  documento?: string;
  data?: string;
  categoria?: string;
  descricao?: string;
  parcelas?: number | string | null;
  itens?: ItemCompra[];
  tentativas?: number;
  faltou?: string[];
  confianca?: string;
  observacoes?: string;
  comprovantes?: number;
  [chave: string]: unknown;
};

/** Uma compra do Mercadinho (resgate) na escolha do gasto. `rede` = "a rede vende" (muda a taxa). */
export type Resgate = { id: number; comprador: string; premio: string; confiancas: number; data: string; status: string; rede: boolean; outro_gasto: number | null };
export type TaxasMercadinho = { fora: number; rede: number };
export type BuscaResgates = { resgates: Resgate[]; taxas: TaxasMercadinho; pode_mudar_taxas: boolean; maximo: number };

export type NovoGasto = {
  valor: string;
  parcelas: number;
  data_gasto: string;
  estabelecimento: string;
  documento_estabelecimento: string;
  categoria_gasto: string;
  descricao: string;
  mercadinho: boolean;
  resgates: Resgate[];
  itens: ItemCompra[];
  ia_dados: LeituraIA | null;
  comprovantes: ArquivoLocal[];
};

// ── Fatura ──────────────────────────────────────────────────────────────────
export type Situacao = 'conferido' | 'divergente' | 'nao_lancado' | 'sem_cobranca';

export type ItemFatura = {
  data: string | null;
  valor: number | null;
  last4: string;
  estabelecimento: string;
  parcela: string;
  categoria: string;
  cidade: string;
  detalhe: string;
  internacional: boolean;
  iof: boolean;
};

export type GastoCurto = { id: number; data: string; valor: number; parcelas: number; estabelecimento: string; descricao: string; categoria: string; lancado_por: string | null; chamado: number | null };

export type Leitura = {
  nome: string;
  declarado: number | null;
  declarado_nacional: number | null;
  declarado_internacional: number | null;
  lido: number | null;
  lido_nacional: number | null;
  lido_internacional: number | null;
  lancamentos: number;
  internacionais: number;
  confere: boolean;
  diferenca: number | null;
};

export type Relatorio = {
  total_fatura: number;
  total_extrato: number;
  total_conferido: number;
  percentual_conciliado: number;
  diferenca_total: number;
  total_divergencia: number;
  total_so_na_fatura: number;
  total_so_no_extrato: number;
  contagem: Record<Situacao, number>;
  por_categoria: { categoria: string; valor: number }[];
  linhas?: { situacao: Situacao; fatura: ItemFatura | null; gasto: GastoCurto | null; diferenca: number | null; parcelado: boolean; total_parcelado: number | null }[];
};

export type FaturaGeral = {
  referencia: string;
  vencimento: string | null;
  arquivo: string;
  total_declarado: number | null;
  total_lido: number;
  confere_total: boolean;
  total_portal: number;
  total_conferido: number;
  percentual_conciliado: number;
  total_nao_cadastrados: number;
  finais: { final: string; leitura: Leitura | null; cartao: CartaoResumo | null; ambiguo: boolean; candidatos: { id: number; titulo: string; ativo: boolean }[]; relatorio: Relatorio | null }[];
  fora_da_fatura: CartaoResumo[];
};

export type RespostaGeral = { geral: FaturaGeral | null; avisos: string[]; pode_limpar: boolean };

export type ConciliacaoCartao = {
  cartao: CartaoResumo;
  pode_gerir: boolean;
  pode_limpar: boolean;
  avisos: string[];
  conciliacao: {
    referencia: string | null;
    arquivo: string;
    janela: Periodo;
    internacionais: number;
    conferencia: Leitura | null;
    relatorio: Relatorio;
    outros_cartoes: { final: string; nome: string; total: number | null; cartao: { id: number; titulo: string } | null }[];
  } | null;
};

export type Acesso = { id: number; pessoa: Pessoa; email: string; observacao: string; liberado_por: string | null; criado_em: string | null };
export type Acessos = { acessos: Acesso[]; sem_tabela: boolean; explicacao: string };

export type Link = { url: string; nome: string };

function limpo(f: FiltroPainel) {
  const p: Record<string, string> = {};
  for (const [k, v] of Object.entries(f)) {
    if (v === undefined || v === null || v === '') continue;
    p[k] = String(v);
  }
  return p;
}

function anexar(corpo: FormData, campo: string, a: ArquivoLocal) {
  // React Native aceita {uri, name, type} no FormData.
  corpo.append(campo, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
}

function pdfDaFatura(arquivo: ArquivoLocal, referencia?: string) {
  const corpo = new FormData();
  anexar(corpo, 'fatura', arquivo);
  if (referencia) corpo.append('referencia', referencia);
  return corpo;
}

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: LONGO };

export const cartoes = {
  async painel(f: FiltroPainel) {
    const { data } = await api.get<Painel>(`${BASE}/`, { params: limpo(f) });
    return data;
  },
  async opcoes() {
    const { data } = await api.get<Opcoes>(`${BASE}/opcoes/`);
    return data;
  },
  async criar(c: NovoCartao) {
    const { data } = await api.post<Feito & { cartao: CartaoResumo }>(`${BASE}/novo/`, c);
    return data;
  },
  async extrato(id: number, p: { de?: string; ate?: string }) {
    const { data } = await api.get<Extrato>(`${BASE}/${id}/`, { params: limpo(p) });
    return data;
  },
  async ativo(id: number, ativo: boolean, motivo: string) {
    const { data } = await api.post<Feito & { cartao: CartaoResumo }>(`${BASE}/${id}/ativo/`, { ativo, motivo });
    return data;
  },
  async responsavel(id: number, responsavel: number, motivo: string) {
    const { data } = await api.post<Feito & { cartao: CartaoResumo }>(`${BASE}/${id}/responsavel/`, { responsavel, motivo });
    return data;
  },
  async linkExtrato(id: number, p: { de?: string; ate?: string }) {
    const { data } = await api.get<Link>(`${BASE}/${id}/exportar/`, { params: limpo(p) });
    return data;
  },
  /** A IA do comprovante (a mesma da tela web): lê fotos/PDFs e o texto, devolve os campos. Nada é gravado. */
  async analisar(id: number, comprovantes: ArquivoLocal[], texto: string, mercadinho: boolean) {
    const corpo = new FormData();
    comprovantes.forEach((a) => anexar(corpo, 'foto', a));
    corpo.append('manual_text', texto);
    if (mercadinho) corpo.append('mercadinho', '1');
    const { data } = await api.post<LeituraIA>(`${BASE}/${id}/gasto/analisar/`, corpo, MULTIPART);
    return data;
  },
  async resgates(q: string) {
    const { data } = await api.get<BuscaResgates>(`${BASE}/mercadinho/resgates/`, { params: q ? { q } : {} });
    return data;
  },
  async mudarTaxas(t: { fora: string; rede: string }) {
    const { data } = await api.post<{ mensagem: string; taxas: TaxasMercadinho }>(`${BASE}/mercadinho/taxas/`, t);
    return data;
  },
  async lancar(id: number, g: NovoGasto) {
    const corpo = new FormData();
    corpo.append('valor', g.valor);
    corpo.append('parcelas', String(g.parcelas));
    corpo.append('data_gasto', g.data_gasto);
    corpo.append('estabelecimento', g.estabelecimento);
    corpo.append('documento_estabelecimento', g.documento_estabelecimento);
    corpo.append('categoria_gasto', g.categoria_gasto);
    corpo.append('descricao', g.descricao);
    corpo.append('mercadinho', g.mercadinho ? '1' : '');
    corpo.append('resgates_json', JSON.stringify(g.mercadinho ? g.resgates.map((r) => ({ id: r.id, rede: r.rede })) : []));
    corpo.append('itens_json', JSON.stringify(g.itens));
    corpo.append('ia_dados', g.ia_dados ? JSON.stringify(g.ia_dados) : '');
    g.comprovantes.forEach((a) => anexar(corpo, 'foto', a));
    const { data } = await api.post<Feito & { gasto: Gasto }>(`${BASE}/${id}/gasto/`, corpo, MULTIPART);
    return data;
  },
  async faturaGeral() {
    const { data } = await api.get<RespostaGeral>(`${BASE}/fatura/`);
    return data;
  },
  async lerFaturaGeral(arquivo: ArquivoLocal, referencia?: string) {
    const { data } = await api.post<RespostaGeral>(`${BASE}/fatura/`, pdfDaFatura(arquivo, referencia), MULTIPART);
    return data;
  },
  async linkFaturaGeral() {
    const { data } = await api.get<Link>(`${BASE}/fatura/exportar/`);
    return data;
  },
  async limpar(cartao?: number) {
    const { data } = await api.post<{ mensagem: string }>(`${BASE}/fatura/limpar/`, cartao ? { cartao } : {});
    return data;
  },
  async faturaCartao(id: number, geral: boolean) {
    const { data } = await api.get<ConciliacaoCartao>(`${BASE}/${id}/fatura/`, { params: geral ? { geral: '1' } : {} });
    return data;
  },
  async lerFaturaCartao(id: number, arquivo: ArquivoLocal, referencia?: string) {
    const { data } = await api.post<ConciliacaoCartao>(`${BASE}/${id}/fatura/`, pdfDaFatura(arquivo, referencia), MULTIPART);
    return data;
  },
  async linkFaturaCartao(id: number) {
    const { data } = await api.get<Link>(`${BASE}/${id}/fatura/exportar/`);
    return data;
  },
  /** Quais itens do gasto já lançado NÃO são do Mercadinho (posições na lista); o chamado acompanha. */
  async separarItens(gasto: number, fora: number[]) {
    const { data } = await api.post<Feito & { gasto: Gasto }>(`${BASE}/gasto/${gasto}/itens/`, { fora });
    return data;
  },
  async acessos() {
    const { data } = await api.get<Acessos>(`${BASE}/acessos/`);
    return data;
  },
  async liberar(user: number, observacao: string) {
    const { data } = await api.post<Feito & { acessos: Acesso[] }>(`${BASE}/acessos/`, { user, observacao });
    return data;
  },
  async remover(id: number) {
    const { data } = await api.post<Feito & { acessos: Acesso[] }>(`${BASE}/acessos/${id}/remover/`);
    return data;
  },
};
