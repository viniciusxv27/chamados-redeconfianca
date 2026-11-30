/** Módulo Mercadinho (/api/mobile/v1/m/mercadinho/): vitrine de prêmios, resgate com C$ e meus resgates. */
import { api } from '../api';
import type { Pagina } from '../tipos';

export type OrdemVitrine = 'relevancia' | 'menor_valor' | 'maior_valor' | 'recentes';
export type StatusResgate = 'PENDENTE' | 'APROVADO' | 'ENTREGUE' | 'CANCELADO';

export type CategoriaPremio = { id: number; nome: string };

export type PremioResumo = {
  id: number;
  nome: string;
  categoria: CategoriaPremio | null;
  imagem: string | null;
  /** Preço cheio em C$. */
  valor: number;
  /** O que sai do saldo (com desconto, se houver). */
  valor_final: number;
  desconto_percentual: number | null;
  destaque: boolean;
  /** null = estoque ilimitado. */
  restantes: number | null;
  disponivel: boolean;
  saldo_suficiente: boolean;
  valido_ate: string | null;
};

/** Campo que o prêmio pede no resgate (Numeração, Cor…). */
export type CampoResgate = { nome: string; obrigatorio: boolean };

export type Premio = PremioResumo & {
  descricao: string | null;
  termos: string | null;
  campos: CampoResgate[];
  saldo: number;
  caminho_web: string;
};

export type PaginaVitrine = Pagina<PremioResumo> & {
  /** Só na primeira página. */
  saldo?: number;
  categorias?: CategoriaPremio[];
  aguardando_retirada?: { id: number; premio: string; retirar_ate: string }[];
  pendentes?: number;
  pode_gerenciar?: boolean;
};

export type Resgate = {
  id: number;
  premio: { id: number; nome: string; imagem: string | null };
  status: StatusResgate;
  status_nome: string;
  valor: number;
  resgatado_em: string | null;
  aprovado_em: string | null;
  entregue_em: string | null;
  /** Data (AAAA-MM-DD) limite para retirar na SEDE. */
  retirar_ate: string | null;
  aguardando_retirada: boolean;
  observacao: string | null;
  /** O que a pessoa preencheu nos campos do prêmio. */
  informacoes: { nome: string; valor: string }[];
  pode_cancelar: boolean;
};

export type PaginaResgates = Pagina<Resgate> & { contagem?: Record<StatusResgate, number>; saldo?: number };

export type FiltroVitrine = { busca?: string; categoria?: number; ordem?: OrdemVitrine };

export const mercadinho = {
  async vitrine(f: FiltroVitrine, pagina: number) {
    const { data } = await api.get<PaginaVitrine>('/m/mercadinho/', { params: { ...f, pagina } });
    return data;
  },
  async premio(id: number) {
    const { data } = await api.get<Premio>(`/m/mercadinho/premios/${id}/`);
    return data;
  },
  /** `respostas` na ordem de `Premio.campos` (a web lê resposta_0, resposta_1…). */
  async resgatar(id: number, respostas: string[] = []) {
    const { data } = await api.post<{ mensagem: string; saldo: number; resgate: Resgate | null }>(`/m/mercadinho/premios/${id}/resgatar/`, { respostas });
    return data;
  },
  async resgates(situacao: StatusResgate | undefined, pagina: number) {
    const { data } = await api.get<PaginaResgates>('/m/mercadinho/resgates/', { params: { situacao, pagina } });
    return data;
  },
  async cancelar(id: number) {
    const { data } = await api.post<{ mensagem: string; saldo: number; resgate: Resgate }>(`/m/mercadinho/resgates/${id}/cancelar/`);
    return data;
  },
  async sugerir(corpo: { link: string; nome?: string; observacao?: string }) {
    const { data } = await api.post<{ mensagem: string }>('/m/mercadinho/sugerir/', corpo);
    return data;
  },
};

// ── Gestão (/m/mercadinho/gestao/): só quem administra os prêmios ─────────────

const G = '/m/mercadinho/gestao';

export type Opcao = { valor: string; rotulo: string };
export type Prioridade = 'BAIXA' | 'NORMAL' | 'ALTA' | 'DESTAQUE';

export type PainelGestao = {
  premios: { total: number; ativos: number; pausados: number; excluidos: number; esgotados: number };
  resgates: Record<StatusResgate, number>;
  cs_em_circulacao: number;
  sugestoes_pendentes: number;
  descontos_ativos: number;
  caminho_web: string;
};

export type PremioGestao = {
  id: number;
  nome: string;
  categoria: CategoriaPremio | null;
  imagem: string | null;
  valor: number;
  valor_final: number;
  desconto_percentual: number | null;
  prioridade: Prioridade;
  prioridade_nome: string;
  ativo: boolean;
  excluido: boolean;
  excluido_em: string | null;
  ilimitado: boolean;
  estoque_total: number;
  /** null = ilimitado. */
  restantes: number | null;
  esgotado: boolean;
  disponivel: boolean;
  valido_ate: string | null;
  resgates: { ativos: number | null; pendentes: number | null; aprovados: number | null; entregues: number | null; cancelados: number | null };
};

export type ResgateGestao = {
  id: number;
  premio: { id: number; nome: string; imagem: string | null; categoria: string | null };
  pessoa: { id: number; nome: string; email: string; telefone: string | null; setor: string | null; foto: string | null };
  status: StatusResgate;
  status_nome: string;
  valor: number;
  resgatado_em: string | null;
  aprovado_em: string | null;
  entregue_em: string | null;
  atualizado_por: string | null;
  retirar_ate: string | null;
  avisado_em: string | null;
  observacao: string | null;
  informacoes: { nome: string; valor: string }[];
  acoes: { aprovar: boolean; avisar_retirada: boolean; entregar: boolean; cancelar: boolean };
};

export type PremioFormulario = PremioGestao & {
  descricao: string;
  termos: string;
  campos: CampoResgate[];
  estoque_disponivel: number | null;
  resgates_ativos: number;
  resgates_recentes: ResgateGestao[];
  categorias: CategoriaPremio[];
  prioridades: Opcao[];
  caminho_web: string;
};

export type DadosPremio = {
  nome: string;
  descricao: string;
  categoria: number | null;
  valor: string;
  /** % do desconto; vazio = sem desconto. */
  desconto: string;
  prioridade: Prioridade;
  /** No cadastro: o estoque total. Na edição: o disponível agora. */
  estoque: string;
  ilimitado: boolean;
  termos: string;
  /** AAAA-MM-DD ou vazio. */
  valido_ate: string;
  ativo: boolean;
  remover_imagem: boolean;
  campos: CampoResgate[];
  imagem: { uri: string; nome: string; tipo: string } | null;
};

export type Desconto = {
  id: number;
  nome: string;
  codigo: string;
  descricao: string;
  tipo: 'PERCENTAGE' | 'FIXED';
  tipo_nome: string;
  valor: number;
  minimo: number;
  maximo: number | null;
  valido_de: string | null;
  valido_ate: string | null;
  usos: number;
  max_usos: number | null;
  ativo: boolean;
  valido: boolean;
  categorias: CategoriaPremio[];
};

export type DadosDesconto = {
  nome: string;
  codigo: string;
  descricao: string;
  tipo: 'PERCENTAGE' | 'FIXED';
  valor: string;
  minimo: string;
  maximo: string;
  valido_de: string;
  valido_ate: string;
  max_usos: string;
  ativo: boolean;
  categorias: number[];
};

export type Sugestao = {
  id: number;
  link: string;
  nome: string | null;
  observacao: string | null;
  status: 'PENDENTE' | 'APROVADA' | 'RECUSADA';
  status_nome: string;
  resposta: string | null;
  pessoa: { id: number; nome: string; setor: string | null; foto: string | null };
  analisado_por: string | null;
  analisado_em: string | null;
  criado_em: string | null;
};

function corpoDoPremio(d: DadosPremio) {
  const corpo = new FormData();
  const campos: [string, string][] = [
    ['nome', d.nome],
    ['descricao', d.descricao],
    ['categoria', d.categoria ? String(d.categoria) : ''],
    ['valor', d.valor],
    ['desconto', d.desconto],
    ['prioridade', d.prioridade],
    ['estoque', d.estoque || '0'],
    ['ilimitado', d.ilimitado ? '1' : '0'],
    ['termos', d.termos],
    ['valido_ate', d.valido_ate],
    ['ativo', d.ativo ? '1' : '0'],
    ['remover_imagem', d.remover_imagem ? '1' : '0'],
    ['campos', JSON.stringify(d.campos.filter((c) => c.nome.trim()))],
  ];
  campos.forEach(([k, v]) => corpo.append(k, v));
  if (d.imagem) corpo.append('imagem', { uri: d.imagem.uri, name: d.imagem.nome, type: d.imagem.tipo } as unknown as Blob);
  return corpo;
}

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 };

export const mercadinhoGestao = {
  async painel() {
    const { data } = await api.get<PainelGestao>(`${G}/`);
    return data;
  },
  async formulario() {
    const { data } = await api.get<{ categorias: CategoriaPremio[]; prioridades: Opcao[] }>(`${G}/formulario/`);
    return data;
  },
  async premios(f: { excluidos?: boolean; busca?: string }, pagina: number) {
    const { data } = await api.get<Pagina<PremioGestao>>(`${G}/premios/`, { params: { excluidos: f.excluidos ? 1 : undefined, busca: f.busca || undefined, pagina } });
    return data;
  },
  async premio(id: number) {
    const { data } = await api.get<PremioFormulario>(`${G}/premios/${id}/`);
    return data;
  },
  async salvarPremio(id: number | null, d: DadosPremio) {
    const { data } = await api.post<{ mensagem: string; premio: PremioGestao | null }>(id ? `${G}/premios/${id}/` : `${G}/premios/`, corpoDoPremio(d), MULTIPART);
    return data;
  },
  async acaoPremio(id: number, acao: 'status' | 'excluir' | 'restaurar') {
    const { data } = await api.post<{ mensagem: string; premio: PremioGestao | null }>(`${G}/premios/${id}/${acao}/`);
    return data;
  },
  async resgates(f: { status?: StatusResgate; busca?: string; premio?: number }, pagina: number) {
    const { data } = await api.get<Pagina<ResgateGestao> & { contagem?: Record<StatusResgate, number>; planilha?: string }>(`${G}/resgates/`, {
      params: { status: f.status, busca: f.busca || undefined, premio: f.premio, pagina },
    });
    return data;
  },
  async mudarResgate(id: number, status: 'APROVADO' | 'ENTREGUE' | 'CANCELADO', observacao = '') {
    const { data } = await api.post<{ mensagem: string; resgate: ResgateGestao }>(`${G}/resgates/${id}/status/`, { status, observacao });
    return data;
  },
  async avisarRetirada(id: number, prazo: string) {
    const { data } = await api.post<{ mensagem: string; resgate: ResgateGestao }>(`${G}/resgates/${id}/retirada/`, { prazo });
    return data;
  },
  async descontos(status: string, pagina: number) {
    const { data } = await api.get<Pagina<Desconto> & { total?: number; ativos?: number; categorias?: CategoriaPremio[]; tipos?: Opcao[] }>(`${G}/descontos/`, {
      params: { status, pagina },
    });
    return data;
  },
  async desconto(id: number) {
    const { data } = await api.get<Desconto & { categorias_disponiveis: CategoriaPremio[]; tipos: Opcao[] }>(`${G}/descontos/${id}/`);
    return data;
  },
  async salvarDesconto(id: number | null, d: DadosDesconto) {
    const { data } = await api.post<{ mensagem: string; desconto: Desconto | null }>(id ? `${G}/descontos/${id}/` : `${G}/descontos/`, { ...d, ativo: d.ativo ? '1' : '0' });
    return data;
  },
  async excluirDesconto(id: number) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/descontos/${id}/excluir/`);
    return data;
  },
  async sugestoes(situacao: string, pagina: number) {
    const { data } = await api.get<Pagina<Sugestao> & { pendentes?: number }>(`${G}/sugestoes/`, { params: { situacao, pagina } });
    return data;
  },
  async responderSugestao(id: number, decisao: 'APROVADA' | 'RECUSADA', resposta: string) {
    const { data } = await api.post<{ mensagem: string; sugestao: Sugestao }>(`${G}/sugestoes/${id}/`, { decisao, resposta });
    return data;
  },
};
