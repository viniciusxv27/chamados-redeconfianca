/** Gestão de metas (/gestao-metas/ do portal): a meta do mês de cada loja, pilar a pilar. */
import { api } from '../api';

const BASE = '/m/gestao_metas';

export type CompetenciaResumo = {
  codigo: string;
  rotulo: string;
  rotulo_curto: string;
  fechada: boolean;
  status_nome: string;
  metas: number | null;
  observacao: string | null;
};

export type InicioGestaoMetas = {
  papel: 'SUPERADMIN' | 'EDITOR' | 'VISUALIZADOR';
  papel_rotulo: string;
  pode_editar: boolean;
  e_superadmin: boolean;
  lojas_ativas: number;
  competencias: CompetenciaResumo[];
  /** Mês sugerido para abrir (AAAA-MM): o seguinte à competência mais nova. */
  sugestao: string;
  sugestao_rotulo: string;
  meses_com_dado: { mes: string; rotulo: string; n: number }[];
  importacoes: ImportacaoResumo[];
  url_web: string;
};

export type TipoImportacao = 'BASE' | 'BANCO' | 'META_VIVO' | 'PLANILHA';
export type StatusImportacao = 'PREVIA' | 'APLICADA' | 'DESCARTADA';

export type ImportacaoResumo = {
  id: number;
  tipo: TipoImportacao;
  tipo_nome: string;
  status: StatusImportacao;
  status_nome: string;
  arquivo: string | null;
  resumo: string | null;
  competencia: string | null;
  competencia_rotulo: string | null;
  substituir: boolean;
  criado_em: string;
  aplicado_em: string | null;
  criado_por: string | null;
};

export type TelaImportar = {
  pode_editar: boolean;
  competencias: { id: number; codigo: string; rotulo: string; fechada: boolean }[];
  competencia: string | null;
  competencia_id: number | null;
  meses_banco: { codigo: string; rotulo: string; tem: boolean }[];
  outros_meses: { codigo: string; rotulo: string }[];
  importacoes: ImportacaoResumo[];
};

/** Arquivo escolhido no aparelho (expo-document-picker). */
export type ArquivoEscolhido = { uri: string; nome: string; tipo: string; tamanho?: number | null };

export type PedidoImportacao =
  | { tipo: 'base'; arquivos: ArquivoEscolhido[]; substituir: boolean }
  | { tipo: 'banco'; meses: string[]; substituir: boolean }
  | { tipo: 'meta_vivo'; arquivo: ArquivoEscolhido; competencia_id: number }
  | { tipo: 'planilha'; arquivo: ArquivoEscolhido; competencia_planilha: string; substituir: boolean };

export type CelulaPrevia = { valor?: number | null; qtd?: number | null; tv?: number | null; fixa?: number | null; atual?: number | null; atual_qtd?: number | null };
export type LinhaPrevia = { nome: string; reconhecida: boolean; pilares: Record<string, CelulaPrevia> };

export type Importacao = ImportacaoResumo & {
  pode_editar: boolean;
  nao_reconhecidas: string[];
  falhas: string[];
  aviso_mes: string | null;
  aviso_fixa?: string | null;
  ignoradas: { motivo: string; n: number }[];
  pilares: { valor: string; rotulo: string }[];
  grades?: { mes: string; rotulo: string; linhas: LinhaPrevia[] }[];
  aba?: string | null;
  linhas_vivo?: LinhaPrevia[];
  planilha?: {
    mes: string;
    mes_anterior: string;
    n_vivo: number;
    n_metas: number;
    n_anteriores: number;
    por_pilar: { rotulo: string; n: number }[];
    primeiro_mes: string | null;
    ultimo_mes: string | null;
    lojas: { nome: string; pdv_vivo: string | null }[];
    novas_lojas: string[];
  };
};

export type LojaMeta = { id: number; nome: string; pdv_vivo: string; apelidos: string; setor_id: number | null; setor: string | null; regiao: string; ordem: number; ativa: boolean };
export type TelaLojas = { pode_editar: boolean; lojas: LojaMeta[]; setores: { id: number; nome: string }[]; regioes: { valor: string; rotulo: string }[] };

export type PapelAcesso = 'EDITOR' | 'VISUALIZADOR';
export type TelaAcessos = {
  acessos: { id: number; tipo: 'pessoa' | 'grupo'; nome: string; detalhe: string | null; papel: PapelAcesso; papel_nome: string }[];
  papeis: { valor: PapelAcesso; rotulo: string }[];
  grupos: { id: number; nome: string }[];
  pessoas: { id: number; nome: string; detalhe: string | null }[];
};

type Ok = { ok: boolean; mensagem: string };

export type Decisao = 'CIMA' | 'BAIXO';

/** Uma loja (ou subtotal: RJ, ES, SP, REDE) num pilar. Variações são frações (0,1 = +10%). */
export type LinhaMeta = {
  meses: (number | null)[];
  media_quad: number | null;
  real_ano_anterior: number | null;
  meta_vivo: number | null;
  meta_anterior: number | null;
  meta: number | null;
  /** O que vale como meta do mês: a meta (R$) ou, na Fixa, a nova meta (quantidade). */
  alvo: number | null;
  mxm: number | null;
  yxy: number | null;
  mxquad: number | null;
  mxmeta: number | null;
  /** Consultores da loja no Quadro de HC (null/0 = sem HC). */
  hc?: number | null;
  /** Meta por consultor: a meta ÷ HC, todos como 100% (só referência; a divisão oficial é a do Salvar). */
  meta_por_cn?: number | null;
  // Fixa
  meses_valor?: (number | null)[];
  media_quad_valor?: number | null;
  ticket?: number | null;
  ticket_da_rede?: boolean;
  qtd_cns?: number | null;
  qtd?: number | null;
  cima?: number | null;
  baixo?: number | null;
  decisao?: Decisao;
  nova_meta?: number | null;
  /** Real do ano anterior (Fixa) veio da contagem do banco de vendas: o realizado gravado não tinha a quantidade. */
  ano_do_banco?: boolean;
  // Loja
  loja_id?: number;
  loja?: string;
  regiao?: string | null;
  divisao?: { nome: string; percentual: number; meta: number | null }[];
  // Subtotal
  titulo?: string;
  qtd_lojas?: number;
};

export type Competencia = CompetenciaResumo & {
  anterior: string | null;
  seguinte: string | null;
  pilar: string;
  pilar_nome: string;
  fixa: boolean;
  pilares: { valor: string; rotulo: string }[];
  rotulos: { meses: string[]; ano_anterior: string; mes_anterior: string; competencia: string };
  meses_faltando: string[];
  anterior_ausente: boolean;
  anterior_aberta: boolean;
  pode_editar: boolean;
  pode_fechar: boolean;
  pode_reabrir: boolean;
  origens: { valor: string; rotulo: string }[];
  linhas: LinhaMeta[];
  grupos: LinhaMeta[];
  rede: LinhaMeta;
  /** Planilha .xlsx (link assinado, vale 5 min). */
  excel: string;
  /** "Exportar meta" no modelo METAS-CN (competência fechada e quem edita); null = sem o botão. */
  excel_metas_cn?: string | null;
  url_web: string;
};

export type RealizadoAgora = {
  situacao: 'banco' | 'gravado' | 'futuro' | 'sem_dados';
  /** pilar → loja_id → valores. */
  lojas: Record<string, Record<string, { valor: number; tv: number; fixa: number; qtd: number | null }>>;
  atualizado_em: string | null;
  erro: string;
};

export type CampoMeta = 'meta' | 'qtd_cns' | 'decisao';

export type Divisao = { total: number; consultores: number; base: number; cheios: number; itens: { nome: string; percentual: number; meta: number }[] };

export type ItemHistorico = {
  id: number;
  loja: string | null;
  pilar: string | null;
  pilar_nome: string | null;
  campo: string;
  antes: string | null;
  depois: string | null;
  origem: string | null;
  por: string | null;
  quando: string;
};

export const gestaoMetas = {
  inicio: () => api.get<InicioGestaoMetas>(`${BASE}/`).then((r) => r.data),
  competencia: (codigo: string, pilar: string) => api.get<Competencia>(`${BASE}/${codigo}/`, { params: { pilar } }).then((r) => r.data),
  /** Busca no banco de vendas: pode demorar na 1ª vez (depois fica 10 min em cache no portal). */
  realizadoAgora: (codigo: string, atualizar = false) =>
    api.get<RealizadoAgora>(`${BASE}/${codigo}/realizado-agora/`, { params: atualizar ? { atualizar: 1 } : undefined, timeout: 90_000 }).then((r) => r.data),
  salvar: (codigo: string, corpo: { loja: number; pilar: string; campo: CampoMeta; valor: string }) =>
    api.post<{ ok: boolean; linha: LinhaMeta | null; salvo_em: string | null }>(`${BASE}/${codigo}/salvar/`, corpo).then((r) => r.data),
  dividir: (codigo: string, corpo: { loja: number; pilar: string; campos: Partial<Record<CampoMeta, string>> }) =>
    api
      .post<{ ok: boolean; linha: LinhaMeta | null; salvo_em: string | null; divisao: Divisao; mensagem: string }>(`${BASE}/${codigo}/dividir/`, corpo, { timeout: 60_000 })
      .then((r) => r.data),
  preencher: (codigo: string, corpo: { pilar: string; origem: string; percentual: string; arredondar: string; somente_vazias: boolean }) =>
    api.post<{ ok: boolean; mensagem: string }>(`${BASE}/${codigo}/preencher/`, corpo, { timeout: 60_000 }).then((r) => r.data),
  fechar: (codigo: string, acao: 'fechar' | 'reabrir') => api.post<{ ok: boolean; mensagem: string }>(`${BASE}/${codigo}/fechar/`, { acao }).then((r) => r.data),
  /** Abre a competência do mês (AAAA-MM) — a view `abrir` do portal; já existindo, devolve a mesma. */
  abrir: (mes: string) => api.post<Ok & { codigo: string }>(`${BASE}/abrir/`, { mes }).then((r) => r.data),
  telaImportar: (competencia?: string) => api.get<TelaImportar>(`${BASE}/importar/`, { params: competencia ? { competencia } : undefined }).then((r) => r.data),
  /** Lê o arquivo (ou busca no banco) e devolve a prévia para conferir — nada é gravado ainda. */
  async importar(pedido: PedidoImportacao) {
    if (pedido.tipo === 'banco') {
      const { data } = await api.post<{ ok: boolean; id: number }>(`${BASE}/importar/`, pedido, { timeout: 180_000 });
      return data;
    }
    const corpo = new FormData();
    corpo.append('tipo', pedido.tipo);
    // React Native aceita {uri, name, type} no FormData.
    const anexar = (campo: string, a: ArquivoEscolhido) => corpo.append(campo, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
    if (pedido.tipo === 'base') {
      pedido.arquivos.forEach((a) => anexar('arquivos', a));
      if (pedido.substituir) corpo.append('substituir', '1');
    } else if (pedido.tipo === 'meta_vivo') {
      anexar('arquivo', pedido.arquivo);
      corpo.append('competencia_id', String(pedido.competencia_id));
    } else {
      anexar('arquivo', pedido.arquivo);
      if (pedido.competencia_planilha) corpo.append('competencia_planilha', pedido.competencia_planilha);
      if (pedido.substituir) corpo.append('substituir', '1');
    }
    const { data } = await api.post<{ ok: boolean; id: number }>(`${BASE}/importar/`, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300_000 });
    return data;
  },
  importacao: (id: number) => api.get<Importacao>(`${BASE}/importacoes/${id}/`).then((r) => r.data),
  /** "Conferi — gravar" ou descartar a prévia (a view `importacao_ver` do portal). */
  decidirImportacao: (id: number, acao: 'aplicar' | 'descartar') =>
    api.post<Ok & { competencia: string | null }>(`${BASE}/importacoes/${id}/`, { acao }, { timeout: 120_000 }).then((r) => r.data),
  lojas: () => api.get<TelaLojas>(`${BASE}/lojas/`).then((r) => r.data),
  novaLoja: (nome: string) => api.post<Ok>(`${BASE}/lojas/`, { acao: 'nova', nome }).then((r) => r.data),
  salvarLoja: (loja: Omit<LojaMeta, 'setor'>) =>
    api
      .post<Ok & { loja: LojaMeta }>(`${BASE}/lojas/`, { loja: loja.id, nome: loja.nome, pdv_vivo: loja.pdv_vivo, apelidos: loja.apelidos, setor: loja.setor_id, regiao: loja.regiao, ordem: loja.ordem, ativa: loja.ativa })
      .then((r) => r.data),
  acessos: () => api.get<TelaAcessos>(`${BASE}/acessos/`).then((r) => r.data),
  mudarAcesso: (corpo: { acao: 'adicionar'; alvo: string; papel: PapelAcesso } | { acao: 'papel'; acesso: number; papel: PapelAcesso } | { acao: 'remover'; acesso: number }) =>
    api.post<Ok>(`${BASE}/acessos/`, corpo).then((r) => r.data),
  historico: (codigo: string, pilar: string) => api.get<{ resultados: ItemHistorico[] }>(`${BASE}/${codigo}/historico/`, { params: { pilar: pilar || undefined } }).then((r) => r.data.resultados),
};
