/** Plano de Carreira (/progresso/ do portal): a jornada do consultor até Pleno e o painel do SUPERADMIN. */
import { api } from '../api';

const BASE = '/m/progresso';

export type Situacao = 'ok' | 'falta' | 'aguardando';

export type Requisito = {
  chave: 'tempo' | 'resultado' | 'satisfacao' | 'qualidade' | 'assiduidade' | 'conduta' | 'formacao' | string;
  numero: number;
  titulo: string;
  icone: string | null;
  cor: string | null;
  situacao: Situacao;
  /** 0 a 1. */
  progresso: number;
  progresso_pct: number;
  valor: string;
  dica: string;
  como: string;
  onde: string;
  pilares: { nome: string; media: number | null; meses: number | null; ok: boolean }[];
  trilhas: { id: number; nome: string; feita: boolean }[];
};

export type PedidoPromocao = {
  id: number;
  situacao: 'ANALISE' | 'PROMOVIDO' | 'NAO_AGORA';
  situacao_nome: string;
  criado_em: string;
  decidido_em: string | null;
  decidido_por: string | null;
  parecer: string | null;
  requisitos: { chave: string; titulo: string; valor: string; situacao: Situacao }[];
};

export type Jornada = {
  pessoa: { id: number; nome: string | null; primeiro_nome: string | null; setor: string | null; cargo: string };
  requisitos: Requisito[];
  cumpridos: number;
  total: number;
  percentual: number;
  faltam: number;
  xp: number;
  xp_total: number;
  concluiu: boolean;
  pleno: boolean;
  nivel: 'JR' | 'PLENO';
  nivel_nome: string;
  promovido_em: string | null;
  pedido: PedidoPromocao | null;
  /** Caminho da página do certificado no portal (abre dentro do app), quando já sai. */
  certificado: string | null;
  /** Resumo da jornada (como o visual novo da web): quantos em cada situação e o requisito mais perto de sair. */
  resumo?: { n_ok: number; n_falta: number; n_aguardando: number; mais_perto: { chave: string; titulo: string; progresso_pct: number } | null };
};

export type InicioProgresso = { modo: 'painel'; e_superadmin: true } | ({ modo: 'jornada'; e_superadmin: boolean; novo_pedido: boolean } & Jornada);

export type PessoaPainel = {
  id: number;
  nome: string | null;
  setor: string | null;
  nivel: string;
  cumpridos: number | null;
  total: number | null;
  requisitos: { chave: string; situacao: Situacao }[];
  /** concluiu · perto (faltam até 2) · caminho · sem (ainda sem retrato). */
  grupo?: 'concluiu' | 'perto' | 'caminho' | 'sem';
  pct?: number;
  faltando?: string[];
};

export type VisaoEquipe = {
  resumo: { perto: number; concluiu: number; caminho: number; sem: number; calculados: number; media: number; media_pct: number };
  /** Os 7 requisitos do menos cumprido ao mais cumprido na equipe. */
  gargalos: { titulo: string; cor: string; ok: number; com: number; pct: number }[];
  distribuicao: { n: number; qtd: number; pct: number }[];
  perto_de_subir: { id: number; nome: string | null; setor: string | null; pct: number; faltando: string[] }[];
};

export type Painel = {
  liberado: boolean;
  trilhas: { id: number; nome: string; escolhida: boolean }[];
  pedidos: (PedidoPromocao & { pessoa_id: number; pessoa: string | null; setor: string | null })[];
  decididos: (PedidoPromocao & { pessoa_id: number; pessoa: string | null })[];
  pessoas: PessoaPainel[];
  visao?: VisaoEquipe;
  resultado_em: string | null;
  /** Cálculo de todos os consultores (08/12/2026): o painel dispara sozinho e mostra o andamento. */
  calculo?: AndamentoCalculo;
  /** O retrato mais antigo, quando todos já têm retrato. */
  calculado_em?: string | null;
};

export type AndamentoCalculo = { rodando: boolean; feitos: number; total: number };

export type Lancamentos = {
  ultima_promocao: string | null;
  admissao: string | null;
  resultado_media: number | null;
  resultado_referencia: string;
  satisfacao_nota: number | null;
  qualidade_manual: number | null;
  assiduidade_manual: number | null;
};

export type JornadaPessoa = Jornada & {
  lancamentos: Lancamentos;
  /** Do módulo /advertencias/ (09/12/2026): ``aplicada`` = documento enviado ou assinada (conta na Conduta). */
  advertencias: { id: number; data: string; motivo: string | null; status?: string; aplicada?: boolean; registrado_por: string | null }[];
  pedidos: PedidoPromocao[];
};

/** O formulário de lançamentos manda tudo (como o da web): vazio = automático. */
export type CorpoLancamentos = {
  ultima_promocao: string;
  resultado_media: string;
  resultado_referencia: string;
  satisfacao_nota: string;
  qualidade_manual: string;
  assiduidade_manual: string;
};

type Ok = { ok: boolean; mensagem: string };

export const progresso = {
  /** A jornada de quem está logado (a avaliação lê o D-1 e o ponto: a 1ª do dia pode demorar). */
  inicio: () => api.get<InicioProgresso>(`${BASE}/`, { timeout: 90_000 }).then((r) => r.data),
  painel: () => api.get<Painel>(`${BASE}/painel/`, { timeout: 60_000 }).then((r) => r.data),
  liberar: (liberado: boolean) => api.post<Ok>(`${BASE}/painel/liberar/`, { liberado }).then((r) => r.data),
  trilhas: (ids: number[]) => api.post<Ok>(`${BASE}/painel/trilhas/`, { trilhas: ids }).then((r) => r.data),
  atualizarResultado: () => api.post<Ok>(`${BASE}/painel/resultado/`).then((r) => r.data),
  calcularTodos: () => api.post<{ mensagem: string; calculo: AndamentoCalculo }>(`${BASE}/painel/calcular/`).then((r) => r.data),
  andamentoCalculo: () => api.get<AndamentoCalculo>(`${BASE}/painel/calcular/andamento/`).then((r) => r.data),
  pessoa: (id: number) => api.get<JornadaPessoa>(`${BASE}/pessoa/${id}/`, { timeout: 90_000 }).then((r) => r.data),
  salvar: (id: number, corpo: CorpoLancamentos) => api.post<Ok>(`${BASE}/pessoa/${id}/salvar/`, corpo).then((r) => r.data),
  decidir: (pedido: number, decisao: 'PROMOVIDO' | 'NAO_AGORA', parecer: string) => api.post<Ok>(`${BASE}/pedido/${pedido}/decidir/`, { decisao, parecer }).then((r) => r.data),
};
