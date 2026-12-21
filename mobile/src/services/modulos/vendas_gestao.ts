/**
 * Vendas, parte de resultado e gestão (/api/mobile/v1/m/vendas/…): resumo do resultado, /vendas/resultado/, Painel
 * Diário, Parciais, Auditoria D-1, acessos, parâmetros, editar/excluir, exportar e tabela de preços.
 * O servidor confere o acesso de cada um com a regra da web; a tela só desenha o que veio.
 */
import { api } from '../api';
import type { Opcao } from './vendas';

const BASE = '/m/vendas';
/** Painel, Parciais e D-1 fazem conta do mês inteiro da rede: 20 s é pouco na primeira vez. */
const DEMORADO = { timeout: 90_000 };

export type Filtros = Record<string, string>;
const limpo = (f: Filtros) => Object.fromEntries(Object.entries(f).filter(([, v]) => v !== '' && v != null));

// ── Blocos (vendas/painel_ui.py) ──

export type CorMeta = '' | 'ok' | 'atencao' | 'ruim';
export type Celula = { v: string | number; cls: string; ic: string; tit: string };
export type LinhaTabela = { cels: Celula[]; cls: string; q?: Filtros; href?: string };
export type CardPilar = {
  p: string;
  rot: string;
  sem_meta: boolean;
  proj_txt: string;
  proj_cor: CorMeta;
  mes: [string, string][];
  dia: [string, string][];
  ating: [string, string, CorMeta][];
  qual: [string, string][];
  falta: string;
  falta_pct: number;
  mxm: string;
  mxm_cls: string;
  mxm_sub: string;
  axa: string;
  axa_sub: string;
  /** Quebras do pilar no "Ver detalhes" (21/12/2026): TV e Banda Larga na Fixa, SIM Card em Smartphones. */
  subs?: { rot: string; ic?: string; linhas: [string, string][] }[];
};

export type Bloco =
  | { tipo: 'kpis'; titulo: string; itens: { rot: string; val: string; sub: string; cor: CorMeta }[] }
  | {
      tipo: 'semaforo';
      titulo: string;
      itens: { p: string; rot: string; cor: CorMeta; pct: string; largura: number; real: string; meta: string; proj: string; falta: string; sem_meta: boolean }[];
    }
  | { tipo: 'pilares'; titulo: string; cards: CardPilar[] }
  | { tipo: 'minis'; titulo: string; cards: { rot: string; linhas: [string, string][] }[] }
  | { tipo: 'tabela'; titulo: string; sub: string; cols: { rot: string; cls: string }[]; linhas: LinhaTabela[]; total: { cels: Celula[]; cls: string } | null; vazio: string }
  | { tipo: 'podio'; titulo: string; itens: { pos: number; nome: string; sub: string; val: string; foto: string | null; ini: string }[] }
  | { tipo: 'linhas'; titulo: string; sub: string; series: { nome: string; cor: string; pontos: { rot: string; val: string; pct: number }[] }[] }
  | { tipo: 'barras'; titulo: string; sub: string; itens: { rot: string; val: string; pct: number; sub: string; neg: boolean; cor: CorMeta }[] }
  | { tipo: 'donuts'; titulo: string; sub: string; itens: { rot: string; pct: number | null; txt: string; sub: string; cor: CorMeta }[] }
  | { tipo: 'aviso'; titulo: string; txt: string }
  | { tipo: 'texto'; titulo: string; grupos: { tit: string; itens: string[]; cor: string }[] }
  | { tipo: 'pesos'; linhas: { rot: string; com: number; sem: number }[] }
  | { tipo: 'chips'; itens: { rot: string; ativo: boolean; q: Filtros }[] }
  | { tipo: 'voltar'; rot: string; q: Filtros }
  | { tipo: 'home'; secoes: { titulo: string; paginas: { slug: string; rot: string; desc: string }[] }[] }
  | { tipo: 'grade'; cols: number; blocos: Bloco[] };

export type Papel = 'cn' | 'gerente' | 'coordenador' | 'rede';
export type MeuResultado = { papel: Papel; titulo: string; recorte: string; mes: string; lojas: number; tem_meta: boolean; blocos: Bloco[] };

export type TelaResultado = {
  titulo: string;
  papel: Papel;
  recorte: string;
  data: string;
  hoje: string;
  tem_meta: boolean;
  mes: string;
  filtro: { loja: string; cn: string; pilar: string };
  opcoes: { loja: Opcao[]; cn: Opcao[]; pilar: Opcao[] };
  blocos: Bloco[];
};

export type CampoExtra = { nome: string; rotulo: string; tipo: 'texto' | 'select' | 'data' | 'oculto'; valor: string; opcoes: Opcao[] };
export type OpcaoAtiva = Opcao & { ativo: boolean };

export type TelaPainel = {
  pagina: string;
  titulo: string;
  descricao: string;
  recorte: string;
  data: string;
  hoje: string;
  mes: string;
  tem_meta: boolean;
  visoes: OpcaoAtiva[];
  vers: OpcaoAtiva[];
  filtros: string[];
  filtro: Filtros;
  opcoes: Record<string, Opcao[]>;
  extras: CampoExtra[];
  blocos: Bloco[];
};

export type TelaParciais = {
  pagina: string;
  descricao: string;
  recorte: string;
  data: string;
  hoje: string;
  paginas: Opcao[];
  abas: OpcaoAtiva[];
  aba: string;
  filtro: { escopo: string; pilar: string };
  mostra_pilar: boolean;
  opcoes: { coord: Opcao[]; gerente: Opcao[]; loja: Opcao[]; pilar: Opcao[] };
  extras: CampoExtra[];
  blocos: Bloco[];
};

export const resultado = {
  async meu() {
    const { data } = await api.get<{ resumo: MeuResultado | null }>(`${BASE}/meu-resultado/`, DEMORADO);
    return data.resumo;
  },
  async tela(f: Filtros) {
    const { data } = await api.get<TelaResultado>(`${BASE}/resultado/`, { params: limpo(f), ...DEMORADO });
    return data;
  },
  async painel(pagina: string, f: Filtros) {
    const { data } = await api.get<TelaPainel>(`${BASE}/painel/${encodeURIComponent(pagina)}/`, { params: limpo(f), ...DEMORADO });
    return data;
  },
  async parciais(pagina: string, f: Filtros) {
    const { data } = await api.get<TelaParciais>(`${BASE}/parciais/${encodeURIComponent(pagina)}/`, { params: limpo(f), ...DEMORADO });
    return data;
  },
  /** "Exportar PDF": o servidor monta o A4 deitado da página com os filtros (link de 5 minutos). */
  async pdf(tela: 'resultado' | 'painel' | 'parciais', pagina: string, f: Filtros) {
    const { data } = await api.get<{ url: string; nome: string }>(`${BASE}/pdf/`, { params: { ...limpo(f), tela, pagina } });
    return data;
  },
};

// ── Auditoria D-1 ──

export type StatusD1 = 'PENDENTE' | 'CONFORME' | 'DIVERGENTE' | 'CONTESTADA';
export type AlertaD1 = { nivel: 'alto' | 'medio' | 'baixo'; txt: string; sugere?: string; item?: string };

export type VendaD1 = {
  id: number;
  hora: string;
  dia: string;
  pdv: string;
  vendedor: string;
  cliente: string;
  cpf: string;
  receita: number;
  pilares: string[];
  itens: string[];
  status: StatusD1;
  alertas: AlertaD1[];
  correcao: string;
  contestacao_aberta: boolean;
  receita_antes: number | null;
};

export type ContestacaoD1 = {
  id: number;
  status: 'ABERTA' | 'PROCEDENTE' | 'IMPROCEDENTE';
  rotulo: string;
  texto: string;
  autor: string;
  em: string;
  resposta: string;
  decidido_por: string;
  decidido_em: string;
};

export type VerificacaoD1 = {
  status: string;
  observacao: string;
  revertida: boolean;
  por: string;
  em: string;
  receita_antes: number | null;
  receita_depois: number | null;
  correcoes: { tipo: string; rotulo: string; acao: string; item: string; item_rotulo: string; penalidade: string; resumo: string }[];
  contestacoes: ContestacaoD1[];
};

export type DetalheD1 = VendaD1 & {
  data: string;
  lancada_em: string;
  lancada_por: string;
  telefone: string;
  tipo_venda: string;
  observacao: string;
  comprovante: string;
  pagamentos: { forma: string; valor: number; nsu: string; parcelas: number | null }[];
  produtos: { ref: string; nome: string; pilar: string; qtde: number; valor: number; total: number; sugerido: number | null; editado: boolean; serial: string; sku: string; excluido: boolean }[];
  servicos: {
    ref: string;
    nome: string;
    tipo: string;
    pilar: string;
    valor: number;
    acesso: string;
    plano_anterior: string;
    valor_anterior: number | null;
    delta: number | null;
    ordem: string;
    instalacao: string;
    portabilidade: boolean;
    excluido: boolean;
  }[];
  verificacao: VerificacaoD1 | null;
  rastro: { quando: string; quem: string; tipo: string; txt: string; motivo?: string }[];
};

export type TipoCorrecao = { tipo: string; rotulo: string; alvo: 'produto' | 'servico' | 'item' | 'venda'; campos: string[]; exclui: boolean; acao: string; dica: string };
export type OpcoesD1 = {
  hoje: string;
  correcoes: TipoCorrecao[];
  penalidades: string[];
  planos: { id: number; nome: string; seg: string; valor: number }[];
  lojas: { id: number; nome: string }[];
  vendedores: { id: number; nome: string; loja: string }[];
};
export type Correcao = Record<string, string>;
export type DiaD1 = { dia: string; total: number; verificadas: number; divergentes: number };
export type MinhaD1 = VerificacaoD1 & { id: number; pode_contestar: boolean; destaque: boolean; venda: { id: number; data: string | null; cliente: string; loja: string; total: number } };

type Ok = { ok: true; mensagem: string };

export const d1 = {
  async opcoes() {
    const { data } = await api.get<OpcoesD1>(`${BASE}/d1/opcoes/`, DEMORADO);
    return data;
  },
  async dias(mes: string) {
    const { data } = await api.get<{ mes: string; dias: DiaD1[]; contestacoes_abertas: number }>(`${BASE}/d1/dias/`, { params: { mes }, ...DEMORADO });
    return data;
  },
  async vendas(dia: string) {
    const { data } = await api.get<{ vendas: VendaD1[] }>(`${BASE}/d1/vendas/`, { params: { dia }, ...DEMORADO });
    return data.vendas;
  },
  async contestacoes() {
    const { data } = await api.get<{ vendas: VendaD1[] }>(`${BASE}/d1/contestacoes/`, DEMORADO);
    return data.vendas;
  },
  async busca(q: string) {
    const { data } = await api.get<{ vendas: VendaD1[] }>(`${BASE}/d1/busca/`, { params: { q }, ...DEMORADO });
    return data.vendas;
  },
  async venda(id: number) {
    const { data } = await api.get<DetalheD1>(`${BASE}/d1/venda/${id}/`, DEMORADO);
    return data;
  },
  async verificar(id: number, corpo: { status: 'CONFORME' | 'DIVERGENTE'; correcoes: Correcao[]; observacao: string }) {
    await api.post(`${BASE}/d1/venda/${id}/verificar/`, corpo, DEMORADO);
  },
  async reabrir(id: number, motivo: string) {
    await api.post(`${BASE}/d1/venda/${id}/reabrir/`, { motivo }, DEMORADO);
  },
  async decidir(contestacao: number, procedente: boolean, resposta: string) {
    await api.post(`${BASE}/d1/contestacao/${contestacao}/decidir/`, { procedente, resposta }, DEMORADO);
  },
  async minhas(venda?: string) {
    const { data } = await api.get<{ linhas: MinhaD1[]; divergentes: number }>(`${BASE}/d1/minhas/`, { params: limpo({ venda: venda ?? '' }) });
    return data;
  },
  async contestar(verificacao: number, texto: string) {
    const { data } = await api.post<Ok>(`${BASE}/d1/minhas/`, { verificacao, texto });
    return data;
  },
};

// ── Acessos ──

export type FuncaoVendas = { chave: string; rotulo: string; descricao: string; exige: string[] };
export type PessoaVendas = {
  id: number;
  nome: string;
  loja: string | null;
  ativo_no_portal: boolean;
  grupo: 'com' | 'sem' | 'super';
  pela_loja: boolean;
  permissoes: string[];
  acesso: { ativo: boolean; observacao: string; em: string | null; por: string | null } | null;
};
export type Registro = { quando: string; por: string; registro: string; campo: string; antes: string; depois: string };
export type AcessosVendas = {
  pessoas: PessoaVendas[];
  contagem: { todos: number; com: number; sem: number; super: number };
  funcoes: FuncaoVendas[];
  lojas: { ativo: boolean; permissoes: string[]; pessoas: number; lojas: number; em: string | null; por: string | null };
  historico: Registro[];
};
export type SalvarAcessoVendas =
  | { user: number; permissoes: string[]; ativo: boolean; observacao: string }
  | { user: number; remover: true }
  | { acao: 'lojas'; permissoes: string[] }
  | { acao: 'lojas'; remover: true };

// ── Parâmetros ──

export type PlanoParam = { id: number; nome: string; valor: number; segmentacao: string; ativo: boolean };
export type PlanoForaParam = PlanoParam & { vendas: number; manual: boolean };
export type AdicionalParam = { id: number; tipo: string; nome: string; valor: number; ativo: boolean };
export type Parametros = {
  vivo_mais: number;
  segmentacoes: Opcao[];
  tipos_adicional: Opcao[];
  grupos: { chave: string; rotulo: string; planos: PlanoParam[] }[];
  adicionais: AdicionalParam[];
  categorias_serial: { nome: string; produtos: number; exige: boolean }[];
  planos_fora: PlanoForaParam[];
  planos_fora_total: number;
  historico: Registro[];
};
export type ParteParametro = 'plano' | 'vivo-mais' | 'serial' | 'adicional' | 'fora';

// ── Editar venda ──

export type ValorCampo = string | boolean;
export type FormularioEdicao = {
  id: number;
  versao: string;
  cab: Record<string, ValorCampo>;
  produtos: ({ id: number; titulo: string; categoria: string; calculado: number | null; editado: boolean } & Record<string, ValorCampo | number | null>)[];
  servicos: ({ id: number; titulo: string } & Record<string, ValorCampo | number>)[];
  pagamentos: { n: number; existente: boolean; forma: string; valor: string; nsu: string; parcelas: string; contrato?: string }[];
  total_pagamentos: number;
  segmentacao_cliente: string;
  bloqueios_exclusao: string[];
  recebiveis: number;
  lojas: { id: number; nome: string }[];
  vendedores: { id: number; nome: string }[];
  planos: { id: number; nome: string; valor: number; ativo: boolean }[];
  tipos_servico: Opcao[];
  operadoras: Opcao[];
  formas: Opcao[];
  comprovantes: Opcao[];
  /** Agora Cred e Vivo Pay: o número do contrato (pg<n>_contrato). */
  formas_contrato?: string[];
};

export type RespostaEdicao = (Ok & { existe: boolean }) | { ok: false; erros: string[]; desatualizada: boolean };

// ── Tabela de preços ──

export type ImportarPrecos = {
  pode_avisar: boolean;
  importacoes: {
    id: number;
    quando: string;
    por: string | null;
    origem: string;
    arquivo: string;
    incluidos: number;
    alterados: number;
    sem_mudanca: number;
    removidos: number;
    rejeitados: number;
    erro: string | null;
  }[];
  pessoas?: { id: number; nome: string; loja: string | null; tem_telefone: boolean; escolhido: boolean }[];
  grupos?: { id: string; nome: string; escolhido: boolean }[];
  grupos_erro?: string | null;
  email?: { configurado: boolean; ativo: boolean; ultima_busca: string | null; detalhe: string | null };
};
type Mudanca = { coluna: string; de: string; para: string; pct: string };
export type ResultadoImportacao = {
  arquivo: string;
  variacao?: {
    contagens: { subiram: number; diminuiram: number; novos: number; removidos: number };
    subiram: { nome: string; mudancas: Mudanca[] }[];
    diminuiram: { nome: string; mudancas: Mudanca[] }[];
    novos: { nome: string; preco: string }[];
    removidos: { nome: string; preco: string }[];
  };
  envios?: { id: number | string; nome: string; status: 'enviado' | 'falhou' | 'sem_telefone'; detalhe: string }[] | null;
  popup?: boolean;
  erro_aviso?: string;
  erro_popup?: string;
};
type Variacao = { de: number | null; para: number | null; mudou: boolean; pct: number | null; sobe: boolean } | null;
export type AtualizacoesPreco = {
  produto: string;
  atualizacoes: {
    quando: string;
    origem: string;
    arquivo: string;
    tipo: string;
    tipo_rotulo: string;
    preco: Variacao;
    pix: Variacao;
    matriz: { colunas: { chave: string; rotulo: string }[]; linhas: { grupo: string; mudou: boolean; entrou: boolean; saiu: boolean; celulas: { de: number | null; para: number | null; mudou: boolean }[] }[]; celulas_mudaram: number };
  }[];
  antigas: { quando: string; lista: string; tipo: string; preco: string; mudancas: Partial<Mudanca>[] }[];
  desde: string | null;
};
export type Planilha = { uri: string; name: string; mimeType?: string };

export const gestao = {
  async filtros() {
    const { data } = await api.get<{ servicos: Opcao[]; comprovantes: Opcao[]; lojas: Opcao[]; vendedores: Opcao[] }>(`${BASE}/filtros/`);
    return data;
  },
  async acessos() {
    const { data } = await api.get<AcessosVendas>(`${BASE}/acessos/`, DEMORADO);
    return data;
  },
  async salvarAcesso(corpo: SalvarAcessoVendas) {
    const { data } = await api.post<Ok>(`${BASE}/acessos/`, corpo);
    return data;
  },
  async parametros() {
    const { data } = await api.get<Parametros>(`${BASE}/parametros/`, DEMORADO);
    return data;
  },
  async salvarParametro(parte: ParteParametro, corpo: object) {
    const { data } = await api.post<Ok>(`${BASE}/parametros/${parte}/`, corpo, { timeout: 180_000 });
    return data;
  },
  async planosFora(q: string) {
    const { data } = await api.get<{ itens: PlanoForaParam[] }>(`${BASE}/parametros/fora/`, { params: { q } });
    return data.itens;
  },
  async formulario(id: number) {
    const { data } = await api.get<FormularioEdicao>(`${BASE}/vendas/${id}/editar/`);
    return data;
  },
  /** 400 traz a lista do que corrigir; 409 = a venda mudou no portal depois que o formulário abriu. */
  async editar(id: number, campos: Record<string, string | number | boolean>): Promise<RespostaEdicao> {
    const r = await api.post(`${BASE}/vendas/${id}/editar/`, { campos }, { timeout: 60_000, validateStatus: (s) => s === 200 || s === 400 || s === 409 });
    if (r.status === 200) return r.data;
    return { ok: false, erros: r.data.erros?.length ? r.data.erros : [r.data.erro ?? 'Não deu para salvar.'], desatualizada: r.status === 409 };
  },
  async excluir(id: number, motivo: string, versao: string) {
    const { data } = await api.post<Ok>(`${BASE}/vendas/${id}/excluir/`, { confirmo: true, motivo, versao }, { timeout: 60_000 });
    return data;
  },
  async exportar(f: Filtros, formato: 'xlsx' | 'csv', tipo: 'produto' | 'servico') {
    const { data } = await api.get<{ url: string; nome: string; vendas: number }>(`${BASE}/exportar/`, { params: { ...limpo(f), formato, tipo }, timeout: 60_000 });
    return data;
  },
  async importarPrecos(atualizarGrupos = false) {
    const { data } = await api.get<ImportarPrecos>(`${BASE}/precos/importar/`, { params: atualizarGrupos ? { grupos: 'atualizar' } : {}, ...DEMORADO });
    return data;
  },
  async enviarPrecos(p: Planilha, popup: boolean, aviso: { pessoas: number[]; grupos: string[] } | null) {
    const form = new FormData();
    form.append('arquivo', { uri: p.uri, name: p.name, type: p.mimeType ?? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' } as unknown as Blob);
    form.append('popup', popup ? 'true' : 'false');
    if (aviso) {
      form.append('destinatarios', JSON.stringify(aviso.pessoas));
      form.append('grupos', JSON.stringify(aviso.grupos));
    }
    const { data } = await api.post<Ok & { resultado: ResultadoImportacao | null }>(`${BASE}/precos/importar/`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 300_000,
    });
    return data;
  },
  async categorias() {
    const { data } = await api.get<{ categorias: string[] }>(`${BASE}/precos/novo/`);
    return data.categorias;
  },
  async criarProduto(corpo: Record<string, string>) {
    const { data } = await api.post<Ok>(`${BASE}/precos/novo/`, corpo);
    return data;
  },
  async atualizacoes(id: number) {
    const { data } = await api.get<AtualizacoesPreco>(`${BASE}/precos/${id}/atualizacoes/`);
    return data;
  },
  async sincronizarClientes() {
    const { data } = await api.post<Ok>(`${BASE}/clientes/sincronizar/`, {}, { timeout: 180_000 });
    return data;
  },
  async cnpj(cnpj: string) {
    const { data } = await api.get<{ ok: boolean; erro?: string; empresa?: Record<string, string> }>(`${BASE}/lancar/cnpj/`, { params: { cnpj }, timeout: 60_000 });
    return data;
  },
};
