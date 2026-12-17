/** Módulo Vendas (/api/mobile/v1/m/vendas/): resumo, vendas, tabela de preços, clientes e orçamento. */
import { api } from '../api';
import type { Pagina } from '../tipos';

export type Periodo = 'hoje' | 'mes' | 'todos';
export type Escopo = 'minhas' | 'loja' | 'rede';

export type PodeVendas = {
  rede: boolean;
  clientes: boolean;
  lancar: boolean;
  orcamentos: boolean;
  superadmin: boolean;
  exportar?: boolean;
  produtos_criar?: boolean;
  produtos_importar?: boolean;
  parametros?: boolean;
  clientes_sincronizar?: boolean;
  /** Painel Diário: quem o SUPERADMIN liberou, no recorte do cargo (17/12/2026). */
  painel?: boolean;
  /** Parciais: só o SUPERADMIN. */
  parciais?: boolean;
  d1?: boolean;
  acessos?: boolean;
  /** Aba Bundle (importar e conferir as campanhas): só o SUPERADMIN, no portal. */
  bundles?: boolean;
};

export type ResumoVendas = {
  pode: PodeVendas;
  loja: string | null;
  periodo: Periodo;
  escopo: Escopo;
  tabela_atualizada_em: string | null;
  indicadores: {
    total: number;
    quantidade: number;
    ticket: number;
    pecas: number;
    produtos: number;
    servicos: number;
    hoje: number;
    no_mes: number;
    fake: number;
    delta: number;
    /** Itens com valor final editado à mão no período (vira o filtro `editado=1`). */
    editados?: number;
  };
  serie: { dia: string; n: number }[];
  top_produtos: { nome: string; n: number; total: number }[];
  por_tipo_servico: { tipo: string; n: number; delta: number }[];
  por_loja?: { nome: string; n: number }[];
  por_vendedor?: { nome: string; n: number }[];
};

export type VendaResumo = {
  id: number;
  data: string;
  cliente: string;
  loja: string | null;
  vendedor: string | null;
  total: number;
  total_servicos: number | null;
  forma_pagamento: string | null;
  tipo_venda: string | null;
  itens: string[];
  mais_itens: number;
  numero_fake: boolean;
  /** Só com o filtro `editado=1`: cada item editado à mão, com o calculado, como ficou e quem editou. */
  editados?: EdicaoDeValor[];
};

export type EdicaoDeValor = { produto: string; qtde: number; calculado: number | null; ficou: number; diferenca: number | null; abaixo: boolean; por: string | null };

export type Venda = VendaResumo & {
  cliente_cpf: string | null;
  cliente_telefone: string | null;
  lancada_por: string | null;
  comprovante: string;
  desconto_pix: number | null;
  vivo_mais: boolean;
  vivo_mais_percentual: number | null;
  plano_anterior: string | null;
  observacao: string | null;
  produtos: {
    id: number;
    nome: string;
    sku: string | null;
    cor: string | null;
    serial: string | null;
    qtde: number;
    valor: number;
    valor_sugerido: number | null;
    regra: string | null;
    valor_editado: boolean;
    prateleira_infinita: boolean;
    renova: string[];
    d1_excluido?: boolean;
  }[];
  servicos: {
    id: number;
    servico: string;
    plano: string | null;
    valor: number;
    plano_anterior: string | null;
    valor_anterior: number | null;
    delta: number | null;
    linha: string | null;
    status: string | null;
    portabilidade: boolean;
    numero_fake: boolean;
    data_instalacao?: string | null;
    ordem?: string | null;
    d1_excluido?: boolean;
  }[];
  pagamentos: { forma: string; valor: number; parcelas: number | null; contrato?: string | null }[];
  historico: { quando: string; por: string; motivo: string; linhas: { campo: string; item: string; antes: string; depois: string }[] }[] | null;
  /** Cada campo que já mudou: o valor do lançamento e cada troca (09/12/2026). */
  historico_por_campo?: HistoricoCampo[] | null;
  /** O lançamento como evento do histórico (quem lançou e quando). */
  lancamento?: { quando: string; por: string; data_venda: string | null; pdv: string | null; vendedor: string | null } | null;
  /** O que a auditoria D-1 decidiu; `contestar` = é venda da pessoa e está divergente. */
  d1?: { status: 'CONFORME' | 'DIVERGENTE'; revertida: boolean; em: string | null; por: string | null; contestar: boolean; esteira: boolean } | null;
  pode_editar?: boolean;
  url_web: string;
};

export type HistoricoCampo = {
  campo: string;
  item: string;
  tipo: string;
  original: string;
  atual: string;
  vezes: number;
  mudancas: { antes: string; depois: string; por: string; quando: string; motivo: string }[];
};

/** Um evento do histórico geral (/vendas/historico/, só SUPERADMIN). */
export type EventoHistorico = {
  tipo: 'lancamento' | 'edicao' | 'exclusao';
  quando: string;
  por: string;
  motivo: string;
  venda_id: number | null;
  pdv: string | null;
  vendedor?: string | null;
  cliente?: string | null;
  total?: number;
  produtos?: number;
  servicos?: number;
  resumo?: string | null;
  linhas?: { campo: string; item: string; antes: string; depois: string }[];
};

export type FiltroHistorico = { acao?: '' | 'lancamento' | 'edicao' | 'exclusao'; venda?: string; usuario?: string; pdv?: string };

export type ProdutoResumo = {
  id: number;
  nome: string;
  categoria: string;
  marca: string | null;
  tipo: string | null;
  a_partir: number | null;
  pix: number | null;
  cores: number;
  sku_digitado: { sku: string; cor: string } | null;
};

export type Produto = ProdutoResumo & {
  cod_sap: string | null;
  sku: string | null;
  cor: string | null;
  skus: { sku: string; cor: string }[];
  valor: number | null;
  plano: string | null;
  grupamento: string | null;
  portfolio: string | null;
  categoria_slv: 'aparelho' | 'eletronico' | 'essencial';
  exige_serial: boolean;
  colunas: { chave: string; rotulo: string }[];
  linhas: { grupo: string; celulas: { valor: number | null; menor: boolean }[] }[];
  atualizado_em: string | null;
};

export type PaginaPrecos = Pagina<ProdutoResumo> & {
  abas: { valor: string; rotulo: string; n: number }[];
  filtros?: { sub: Opcao[]; marca: Opcao[]; ordem: Opcao[] };
};

export type ClienteResumo = {
  cpf: string;
  cpf_formatado: string;
  nome: string;
  telefone: string | null;
  ultima_compra: string | null;
  qtd_vendas: number;
  total_gasto: number;
  pdv_ultimo: string | null;
  origem: 'PORTAL' | 'VIVOGO';
};

export type Cliente = ClienteResumo & {
  linha: string | null;
  plano: string | null;
  endereco: string | null;
  primeira_compra: string | null;
  historico?: { quando: string; por: string; campo: string; antes: string; depois: string }[];
  vendas_portal: (VendaResumo & { pode_abrir: boolean })[];
  compras_vivogo: {
    id: string | null;
    data: string | null;
    pdv: string | null;
    vendedor: string | null;
    itens: { item: string; tipo: string; qtde: number; valor: number | null }[];
  }[];
};

export type PaginaClientes = Pagina<ClienteResumo> & {
  /** Só na primeira página. */
  topo?: { total: number; novos: number; ativos: number; recorrentes: number; pdvs: string[]; vivogo_em: string | null; vivogo_falhou_em: string | null; pode_sincronizar: boolean };
};

export type SituacaoCliente = '' | 'ativos' | 'novos' | 'recorrentes' | 'sumidos' | 'portal';

export type Orcamento = {
  id: number;
  cliente: string;
  pilar: string;
  pilar_nome: string;
  numero: string;
  texto: string;
  mensagem: string;
  status: 'ABERTO' | 'ENVIANDO' | 'ENVIADO' | 'FALHA';
  status_nome: string;
  criado_em: string;
  loja: string | null;
  link_whatsapp: string;
};

export type PaginaOrcamentos = Pagina<Orcamento> & {
  modelo: string;
  pilares: { valor: string; rotulo: string }[];
  limite: number;
  hoje: number;
};

export type NovoOrcamento = { cliente_nome: string; pilar: string; numero: string; texto: string };

export type FiltroVendas = {
  periodo: Periodo;
  escopo?: Escopo;
  busca?: string;
  /** Datas (AAAA-MM-DD): quando vêm, valem no lugar do período. */
  de?: string;
  ate?: string;
  loja?: string;
  vendedor?: string;
  servico?: string;
  comprovante?: string;
  fake?: '1';
  /** Só as vendas com item de valor final editado à mão. */
  editado?: '1';
};
export type FiltroPrecos = { busca?: string; categoria?: string; sub?: string; marca?: string; ordem?: '' | 'nome' | 'menor' | 'maior' };
export type FiltroClientes = { busca?: string; situacao?: SituacaoCliente; pdv?: string; ordem?: '' | 'recentes' | 'receita' | 'nome' | 'vendas' };

const BASE = '/m/vendas';

export const vendas = {
  async resumo(f: FiltroVendas) {
    const { data } = await api.get<ResumoVendas>(`${BASE}/`, { params: f });
    return data;
  },
  async listar(f: FiltroVendas, pagina: number) {
    const { data } = await api.get<Pagina<VendaResumo> & { periodo: Periodo; escopo: Escopo; rede: boolean }>(`${BASE}/vendas/`, { params: { ...f, pagina } });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<Venda>(`${BASE}/vendas/${id}/`);
    return data;
  },
  async historico(f: FiltroHistorico, pagina: number) {
    const params = Object.fromEntries(Object.entries({ ...f, pagina }).filter(([, v]) => v !== '' && v !== undefined));
    const { data } = await api.get<{ resultados: EventoHistorico[]; pagina: number; total: number; tem_mais: boolean }>(`${BASE}/historico/`, { params });
    return data;
  },
  async precos(f: FiltroPrecos, pagina: number) {
    const { data } = await api.get<PaginaPrecos>(`${BASE}/precos/`, { params: { ...f, pagina } });
    return data;
  },
  async produto(id: number) {
    const { data } = await api.get<Produto>(`${BASE}/precos/${id}/`);
    return data;
  },
  async clientes(f: FiltroClientes, pagina: number) {
    const { data } = await api.get<PaginaClientes>(`${BASE}/clientes/`, { params: { ...f, pagina } });
    return data;
  },
  async cliente(cpf: string) {
    const { data } = await api.get<Cliente>(`${BASE}/clientes/${encodeURIComponent(cpf)}/`);
    return data;
  },
  async orcamentos(busca: string | undefined, pagina: number) {
    const { data } = await api.get<PaginaOrcamentos>(`${BASE}/orcamentos/`, { params: { busca, pagina } });
    return data;
  },
  async criarOrcamento(o: NovoOrcamento) {
    const { data } = await api.post<Orcamento>(`${BASE}/orcamentos/`, o);
    return data;
  },
};

// ── Lançar venda (/m/vendas/lancar/…: o mesmo caminho da tela /vendas/nova/) ──

export type Opcao = { valor: string; rotulo: string };
export type PessoaOpcao = { id: number; nome: string; detalhe: string | null };

export type CamposServico = {
  plano?: string[];
  plano_anterior?: string[];
  sem_plano?: boolean;
  plano_fora?: boolean;
  portabilidade?: boolean;
  serial?: boolean;
  adicional?: boolean;
  titular?: boolean;
  numero_novo?: boolean;
};

export type FormularioVenda = {
  pode_outros: boolean;
  sem_pdv: boolean;
  loja: { id: number; nome: string } | null;
  eu: PessoaOpcao;
  lojas: { id: number; nome: string }[];
  vendedores: PessoaOpcao[];
  planos: { id: number; nome: string; segmentacao: string; valor: number }[];
  adicionais: { id: number; tipo: string; nome: string; valor: number }[];
  segmentacoes: Opcao[];
  tipos_servico: (Opcao & { campos: CamposServico })[];
  operadoras: Opcao[];
  /** `contrato`: Agora Cred e Vivo Pay pedem o número do contrato (16/12/2026; o app antigo não manda e continua vendendo). */
  formas: (Opcao & { nsu: boolean; parcelas: boolean; contrato?: boolean; contrato_obrigatorio?: boolean })[];
  vivo_mais: number;
  cond_base: string;
  cond_pix: string;
  rotulos_condicao: Record<string, string>;
  /** SUPERADMIN: campanhas de bundle ainda em conferência (só viram oferta depois de publicadas). */
  bundles_em_conferencia?: number;
};

export type ClienteBusca =
  | { ok: false; erro: string }
  | { ok: true; encontrado: false; cpf: string; cpf_formatado: string }
  | {
      ok: true;
      encontrado: true;
      cliente: {
        cpf: string;
        cpf_formatado: string;
        nome: string;
        telefone: string;
        telefone_formatado: string;
        cep: string;
        logradouro: string;
        numero: string;
        complemento: string;
        bairro: string;
        cidade: string;
        uf: string;
        plano_id: number | null;
        plano_nome: string;
        segmentacao: string;
        valor_pago: string;
        origem: 'PORTAL' | 'VIVOGO';
        ultima_compra: string;
        pdv_ultimo: string;
        qtd_vendas: number;
      };
      pre_analise: {
        vazio: boolean;
        plano: { nome: string; segmentacao: string; segmentacao_nome: string; valor: string; fonte: string } | null;
        compras: { data: string; produto: string; valor: string; venda: number | null; pdv: string }[];
      };
    };

export type ProdutoVenda = {
  id: number;
  categoria: string;
  nome: string;
  sku: string;
  cor: string;
  skus: { sku: string; cor: string }[];
  sku_digitado: boolean;
  valor: string;
  categoria_slv: 'aparelho' | 'eletronico' | 'essencial';
  valor_sugerido: string;
  regra: string;
  fabricante: string;
  portfolio: string;
  tipo: string;
  exige_serial: boolean;
  tabela: Record<string, Record<string, string>>;
  grupos: string[];
  grupo_padrao: string;
  condicoes: Record<string, string[]>;
  /** Quantas ofertas de bundle vigentes este aparelho libera (só vem quando há campanha valendo). */
  ofertas?: number;
};

/** Um acessório em bundle para um aparelho do carrinho (vendas/bundles.py:sugestoes). */
export type SugestaoBundle = {
  campanha_id: number;
  campanha: string;
  ate: string;
  oferta_id: string;
  oferta: string;
  grupo: string;
  preco_id: number;
  nome: string;
  valor: string;
  de: string;
  tabela: string;
  produto: ProdutoVenda;
};

export type PlanoFora = { id: number; nome: string; valor: string; segmentacao: string };

export type ErroDaVenda = { erro: string; erros: string[]; etapas: Partial<Record<'cliente' | 'produtos' | 'servicos' | 'pagamento', string[]>> };

const LANCAR = `${BASE}/lancar`;

export const lancar = {
  async formulario() {
    const { data } = await api.get<FormularioVenda>(`${LANCAR}/`);
    return data;
  },
  async cliente(cpf: string) {
    const { data } = await api.get<ClienteBusca>(`${LANCAR}/cliente/`, { params: { cpf } });
    return data;
  },
  async produtos(q: string, segmentacao: string) {
    const { data } = await api.get<{ results: ProdutoVenda[] }>(`${LANCAR}/produtos/`, { params: { q, segmentacao } });
    return data.results;
  },
  /** O preço sugerido de novo para o plano do cliente (a web chama assim quando o plano muda). */
  async produtosPorId(ids: number[], segmentacao: string) {
    const { data } = await api.get<{ results: ProdutoVenda[] }>(`${LANCAR}/produtos/`, { params: { ids: ids.join(','), segmentacao } });
    return data.results;
  },
  async renova(codigo: string) {
    const { data } = await api.get<{ ok: boolean; codigo?: string; aparelho?: string; ja_usado?: boolean; erro?: string }>(`${LANCAR}/renova/`, { params: { codigo } });
    return data;
  },
  /** Os bundles valendo para os aparelhos do carrinho (`ids` = um por aparelho), por id do aparelho. */
  async bundles(ids: number[], segmentacao: string) {
    const { data } = await api.get<{ results: Record<string, SugestaoBundle[]>; hoje?: string }>(`${LANCAR}/bundles/`, { params: { ids: ids.join(','), segmentacao } });
    return data.results ?? {};
  },
  async planosFora(q: string) {
    const { data } = await api.get<{ ok: boolean; itens: PlanoFora[] }>(`${LANCAR}/planos-fora/`, { params: { q } });
    return data.itens ?? [];
  },
  /** 201 → a venda; 400 → os erros por etapa (o ErroApi comum guarda só a mensagem, então o 400 vem como resposta). */
  async gravar(payload: object): Promise<{ ok: true; id: number; url_web: string } | ({ ok: false } & ErroDaVenda)> {
    const r = await api.post(`${LANCAR}/`, payload, { validateStatus: (s) => s === 201 || s === 400 });
    return r.status === 201 ? r.data : { ok: false, ...(r.data as ErroDaVenda) };
  },
};
