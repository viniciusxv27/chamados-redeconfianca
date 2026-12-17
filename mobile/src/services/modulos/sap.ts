/** Módulo Visão SAP (/api/mobile/v1/m/sap/): auditoria SAP × Vivo GO, painel, acessos, Estoque e Estoque LP. */
import { api } from '../api';
import type { Pagina } from '../tipos';

const R = '/m/sap';
/** A leitura do SAP é pesada: a 1ª de cada carga do estoque leva segundos e "Atualizar do SAP", ~30 s. */
const ESTOQUE = { timeout: 90_000 };
const LEITURA = { timeout: 180_000 };

export type Opcao = { valor: string; rotulo: string };
export type Leitura = { quando: string; por: string | null; total: number; novas: number; atualizadas: number; sumiram: number; segundos: number; erro: string | null };

export type InicioSap = {
  auditoria: boolean;
  renova: boolean;
  automacao: boolean;
  e_gestor: boolean;
  gestores: boolean;
  estoque_lp: boolean;
  ultima: Leitura | null;
  caminho_automacao: string | null;
};

// ── Auditoria ────────────────────────────────────────────────────────────────

/** Os mesmos nomes da URL da web (/sap/?grupo=&situacao=&mes=…). */
export type FiltroAuditoria = {
  grupo?: string;
  mes?: string;
  de?: string;
  ate?: string;
  tipo?: string;
  loja?: string;
  situacao?: string;
  presenca?: string;
  comparacao?: string;
  ordem?: string;
  q?: string;
};

export type LinhaSap = {
  id: number;
  data_venda: string | null;
  loja: string | null;
  tipo: string | null;
  tambem: string | null;
  status_nf: string | null;
  venda: string | null;
  nota: string | null;
  cliente: string | null;
  produto: string | null;
  diferente: string | null;
  forma_pagamento: string | null;
  diferenca: number | null;
  valor_sap: number | null;
  valor_vivogo: number | null;
  resolvida: boolean;
  ativa: boolean;
  estado: '' | 'aguardando' | 'pendente' | 'corrigida';
  quem: string | null;
  quando: string | null;
  observacao: string | null;
  /** IMEI digitado errado (15/12/2026): os dois lados do par e por que casou. */
  imei_errado?: ParImeiErrado | null;
  /** Não deu certeza: "Conferir" com o outro serial provável. */
  conferir_imei?: string | null;
};

export type ParImeiErrado = {
  serial_vivogo: string;
  serial_sap: string;
  venda?: string | null;
  nota?: string | null;
  produto_vivogo?: string;
  produto_sap?: string;
  valor_vivogo?: string;
  valor_sap?: string;
  data_vivogo?: string;
  data_sap?: string;
  motivo: string;
  duvida?: string;
};

export type GrupoSap = { valor: string; rotulo: string; n: number; vendas: number | null; valor_vendas: number | null };

export type EscolhasAuditoria = {
  filtros: Record<'grupo' | 'tipo' | 'loja' | 'mes' | 'situacao' | 'presenca' | 'comparacao' | 'q' | 'ordem', string> & { de: string | null; ate: string | null };
  periodo: string;
  grupos: GrupoSap[];
  total_grupos: number;
  meses: Opcao[];
  tipos: Opcao[];
  lojas: Opcao[];
  situacoes: Opcao[];
  presencas: Opcao[];
  ordens: Opcao[];
  comparacoes: Opcao[];
  abertas_antes: number;
  serial_tirados: number;
  limite_desprezivel: number;
  ultima: Leitura | null;
  tem_espelho: boolean;
  e_gestor: boolean;
};

export type PaginaAuditoria = Pagina<LinhaSap> &
  Partial<EscolhasAuditoria> & { resumo?: { total: number; abertas: number; resolvidas: number; percentual: number; em_risco: number } };

export type FichaSap = {
  linha: LinhaSap;
  campos: { coluna: string; valor: string | null }[];
  historico: { quem: string; resolvida: boolean; quando: string; observacao: string }[];
};

export type AgendaSap = { ativo: boolean; intervalo_horas: number; proxima: string | null };

export type PainelSap = EscolhasAuditoria & {
  numeros: { total: number; abertas: number; pendentes: number; aguardando: number; corrigidas: number; corrigidas_marcadas: number; percentual: number; valor_aberto: number };
  por_loja: { loja: string | null; valor_filtro: string; abertas: number; aguardando: number; pendentes: number; total: number; valor: number }[];
  por_tipo: { tipo: string; abertas: number; tratadas: number; valor: number }[];
  idade: { rotulo: string; n: number }[];
  resolvidas: LinhaSap[];
  resolvidas_pendentes: LinhaSap[];
  maiores: LinhaSap[];
  quem: { nome: string; n: number; corrigidas: number; aguardando: number; pendentes: number }[];
  ritmo: { dia: string; n: number }[];
  ritmo_total: number;
  leitura_atrasada: boolean;
  ultima_ok: string | null;
  agenda: AgendaSap;
};

// ── Acessos e gestores ───────────────────────────────────────────────────────

export type PessoaSap = { id: number; nome: string; hierarquia: string; setor: string | null; acesso: boolean; gestor: boolean };
export type GestoresSap = { agenda: AgendaSap; pessoas: PessoaSap[]; ultima: Leitura | null };
export type SalvarGestores = { secao: 'agenda'; ativo: boolean; intervalo_horas: number } | { secao: 'acessos' | 'gestores'; pessoa: number; liberar: boolean };

// ── Estoque ──────────────────────────────────────────────────────────────────

export type AbaEstoque = 'inicio' | 'disponivel' | 'simples' | 'transito' | 'reposicao' | 'detalhado' | 'produtos';
export type SituacaoReposicao = 'critico' | 'ruptura' | 'insuficiente' | 'ok';

export type ProdutoSap = {
  material: string;
  nome: string;
  cor: string | null;
  categoria: string;
  subcategoria: string | null;
  fabricante: string | null;
  gama: string | null;
  descricao_sap: string | null;
  tem_cadastro: boolean;
  voucher: { desconto: number; ate: string | null; desde: string | null } | null;
};

export type LojaComSaldo = { centro: string; nome: string; km: number | null; qtd: number; minha: boolean; cor: string };

export type ItemMatriz = { produto: ProdutoSap; na_loja: number | null; rede: number; onde: LojaComSaldo[]; mais_perto: { centro: string; nome: string; km: number | null; qtd: number } | null };
export type ItemSimples = {
  produto: ProdutoSap;
  cor_categoria: string;
  rede: number;
  na_loja: number | null;
  lojas_com_saldo: number;
  preco: { valor: number; pix: number | null; parcela21: number | null } | null;
  com_voucher: number | null;
  onde: LojaComSaldo[];
  outras_lojas: number;
};
export type ItemReposicao = {
  centro: string;
  loja: string;
  cor_loja: string;
  produto: ProdutoSap;
  livre: number;
  transito: number;
  v30: number;
  v90: number;
  sugestao: number;
  situacao: SituacaoReposicao;
  cobertura: number | null;
  buscar_em: { centro: string; nome: string; km: number | null; sobra: number } | null;
};
export type ItemUnidade = {
  serial: string;
  centro: string;
  loja: string;
  cor_loja: string;
  deposito: string;
  deposito_nome: string;
  tipo_nome: string;
  status: string | null;
  desde: string | null;
  dias: number | null;
  produto: ProdutoSap;
};
export type ItemCatalogo = { produto: ProdutoSap; livre: number; transito: number };
export type ItemEstoque = ItemMatriz | ItemSimples | ItemReposicao | ItemUnidade | ItemCatalogo;

export type Fatia = { chave: string; rotulo: string; cor: string; qtd: number; pct: number; dica?: string };

export type AberturaEstoque = {
  lp: boolean;
  loja: string | null;
  loja_nome: string | null;
  loja_cidade: string | null;
  minha_loja: string;
  lojas: { centro: string; nome: string; uf: string; cidade: string | null }[];
  vizinhas: { centro: string; nome: string; km: number | null }[];
  categorias: string[];
  abas: { valor: AbaEstoque; rotulo: string }[];
  depositos: Opcao[];
  idades: Opcao[];
  fabricantes: string[];
  sem_vendas: boolean;
  quando_mb52: string | null;
  quando_iq09: string | null;
  resumo: { livre: number; transito: number; ruptura: number; criticos: number; sugestao: number };
  cartoes: { nome: string; cor: string; rede: number; loja: number; produtos: number; pct: number }[];
  panorama: {
    lojas: { centro: string; nome: string; uf: string; cor: string; livre: number; transito: number; minha: boolean; pct_livre: number; pct_transito: number }[];
    saude: Fatia[];
    saude_total: number;
    idades: Fatia[];
    idades_total: number;
    parados: number;
    urgentes: ItemReposicao[];
  };
};

export type FiltroEstoque = {
  aba: AbaEstoque;
  loja?: string;
  q?: string;
  categoria?: string;
  serial?: string;
  situacao?: string;
  deposito?: string;
  idade?: string;
  fabricante?: string;
  ordem?: string;
  filtro?: string;
};

export type PaginaEstoque = Pagina<ItemEstoque> & {
  aba: AbaEstoque;
  loja: string | null;
  total_unidades?: number;
  situacoes?: { valor: string; rotulo: string; n: number }[];
  sugestao?: number;
  achados?: ItemUnidade[];
};

type PrecoGrupo = { grupo: string; preco: number; pix: number | null; parcela12: number | null; parcela21: number | null; total21: number | null };
export type PrecoSap = {
  nome: string;
  tabela: string;
  valor: number;
  pix: number | null;
  parcela12: number | null;
  parcela21: number | null;
  total21: number | null;
  grupo: string;
  grupos: PrecoGrupo[];
  portfolio: string;
  atualizado: string;
  pelo_nome?: boolean;
};
export type VoucherSap = { desconto: number; ate: string; desde: string; fonte: string; modelo: string; com_renova: number | null };
type VoucherAntigo = { desconto: number; de: string; ate: string; vigente: boolean };

export type GavetaProduto = {
  produto: { nome: string; cor: string; material: string; categoria: string; subcategoria: string; fabricante: string; descricao_sap: string };
  preco: PrecoSap | null;
  renova: VoucherSap | null;
  renova_historico: VoucherAntigo[];
  lojas: { centro: string; nome: string; livre: number; transito: number; km: number | null; minha: boolean; cor: { forte: string; clara: string } }[];
  livre_rede: number;
  transito_rede: number;
  minha: string;
};

export type GavetaUnidades = {
  modo: 'disponivel' | 'transito';
  loja: string;
  centro: string;
  km: number | null;
  produto: { nome: string; cor: string; material: string; categoria: string; descricao_sap: string };
  quantidade: number;
  sem_serial: number;
  unidades: { serial: string; deposito: string; deposito_nome: string; status: string; desde: string; dias: number | null }[];
};

export type Sugestao = { nome: string; categoria: string; fabricante: string; cores: string[]; livre: number };

export type VoucherGuardado = {
  id: number;
  modelo: string;
  nome_comercial: string | null;
  fabricante: string | null;
  desconto: number;
  inicio: string;
  fim: string;
  situacao: 'futuro' | 'vigente' | 'encerrado';
};

// ── Todas as vendas (ZS103) ──────────────────────────────────────────────────

/** Os mesmos nomes da URL da web (/sap/vendas/?tipo=&nf=…). `de`/`ate` vazios ('') = todo o período; sem eles, o mês. */
export type FiltroVendas = { de?: string; ate?: string; q?: string; tipo?: string; loja?: string; nf?: '' | 'sem' | 'com'; pagamento?: string };
export type CategoriaVenda = 'normal' | 'manual' | 'renova' | 'varejo';

export type ItemVendaSap = {
  id: number;
  data: string | null;
  ordem: string | null;
  nota: string | null;
  tipo: string | null;
  categoria: CategoriaVenda;
  categoria_rotulo: string;
  sem_nf: boolean;
  status_nf: string | null;
  escritorio: string | null;
  loja: string | null;
  cliente: string | null;
  cpf: string | null;
  material: string | null;
  cod_mat: string | null;
  imei: string | null;
  valor_bruto: number | null;
  desconto: number | null;
  valor: number | null;
  pagamento: string | null;
  vendedor: string | null;
};

export type JuntoVarejo = {
  produtos: ItemVendaSap[];
  servicos: { servico: string; venda: string; cancelado: boolean }[];
  sem_vivogo: boolean;
  n_produtos: number;
  n_servicos: number;
  valor_produtos: number;
  nada: boolean;
  cpf: string | null;
  dia: string | null;
};

export type LinhaVendaSap = ItemVendaSap & { junto: JuntoVarejo | null; junto_fim: boolean };
export type ContasVenda = { vendas: number; itens: number; valor: number };
export type DashVendas = ContasVenda & { cartoes: (ContasVenda & { chave: CategoriaVenda; rotulo: string; codigos: string; sem_nf: number })[]; sem_nf: number; valor_sem_nf: number };

export type PaginaVendasSap = Pagina<LinhaVendaSap> & {
  paginas: number;
  por_pagina: number;
  dash: DashVendas | null;
  filtros: { de: string | null; ate: string | null; q: string; tipo: string; loja: string; nf: string; pagamento: string };
  categorias: Opcao[];
  tipos: Opcao[];
  pagamentos: Opcao[];
  lojas: Opcao[];
  ultima_carga: string | null;
  ve_a_rede: boolean;
  loja_do_usuario: string | null;
  sem_loja: boolean;
  varejo_aberto: boolean;
  tem_filtro: boolean;
  erro: string | null;
};

const base = (lp: boolean) => `${R}/${lp ? 'estoque-lp' : 'estoque'}`;

export const sap = {
  inicio: async () => (await api.get<InicioSap>(`${R}/`)).data,
  auditoria: async (f: FiltroAuditoria, pagina: number) => (await api.get<PaginaAuditoria>(`${R}/auditoria/`, { params: { ...f, pagina }, timeout: 60_000 })).data,
  painel: async (f: FiltroAuditoria) => (await api.get<PainelSap>(`${R}/painel/`, { params: f, timeout: 60_000 })).data,
  ficha: async (id: number) => (await api.get<FichaSap>(`${R}/linha/${id}/`)).data,
  marcar: async (id: number, resolvida: boolean, observacao?: string) =>
    (await api.post<{ mensagem: string; linha: LinhaSap }>(`${R}/linha/${id}/marcar/`, { resolvida, observacao: observacao ?? '' })).data,
  atualizar: async () => (await api.post<{ mensagem: string; ultima: Leitura | null }>(`${R}/atualizar/`, {}, LEITURA)).data,
  gestores: async () => (await api.get<GestoresSap>(`${R}/gestores/`)).data,
  salvarGestores: async (corpo: SalvarGestores) => (await api.post<GestoresSap & { mensagem: string }>(`${R}/gestores/`, corpo)).data,

  abertura: async (lp: boolean, loja?: string) => (await api.get<AberturaEstoque>(`${base(lp)}/`, { params: { loja }, ...ESTOQUE })).data,
  lista: async (lp: boolean, f: FiltroEstoque, pagina: number) => (await api.get<PaginaEstoque>(`${base(lp)}/lista/`, { params: { ...f, pagina }, ...ESTOQUE })).data,
  produto: async (lp: boolean, material: string, minha?: string) => (await api.get<GavetaProduto>(`${base(lp)}/produto/`, { params: { material, minha }, ...ESTOQUE })).data,
  unidades: async (lp: boolean, p: { centro: string; material: string; modo: string; minha?: string }) => (await api.get<GavetaUnidades>(`${base(lp)}/unidades/`, { params: p, ...ESTOQUE })).data,
  sugestoes: async (lp: boolean, q: string, categoria?: string) => (await api.get<{ sugestoes: Sugestao[] }>(`${base(lp)}/sugestoes/`, { params: { q, categoria }, ...ESTOQUE })).data.sugestoes,
  exportar: async (tipo: 'detalhado' | 'reposicao', f: Partial<FiltroEstoque>) =>
    (await api.get<{ url: string; nome: string }>(`${R}/estoque/exportar/`, { params: { ...f, aba: undefined, tipo }, ...ESTOQUE })).data,
  vouchers: async (f: { q?: string; data?: string }, pagina: number) => (await api.get<Pagina<VoucherGuardado>>(`${R}/estoque/renova-historico/`, { params: { ...f, pagina } })).data,
  vendas: async (f: FiltroVendas, pagina: number) => (await api.get<PaginaVendasSap>(`${R}/vendas/`, { params: { ...f, pagina }, timeout: 60_000 })).data,
};
