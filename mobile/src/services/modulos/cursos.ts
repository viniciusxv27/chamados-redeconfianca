/**
 * Módulo Cursos (/api/mobile/v1/m/cursos/): cursos Vivo e o comprovante.
 * O curso acontece na plataforma da Vivo; o portal só guarda o comprovante.
 * Gestão (publicar curso, capacitação, conferir comprovante, cobrar as lojas) e histórico também
 * moram aqui; só a configuração do módulo (SUPERADMIN) abre o portal dentro do app.
 */
import { api } from '../api';

const BASE = '/m/cursos';

export type SituacaoCurso = 'NAO_FEZ' | 'RECUSADO' | 'CONFERIR' | 'APROVADO';

export type EnvioCurso = {
  id: number;
  status: 'PENDENTE' | 'APROVADO' | 'RECUSADO';
  status_nome: string;
  nome: string;
  tamanho: number;
  enviado_em: string;
  observacao: string | null;
  revisado_em: string | null;
  /** Link assinado (vale 5 min). */
  url: string | null;
};

export type CursoResumo = {
  id: number;
  tipo: 'FOCO' | 'CAPACITACAO';
  tipo_nome: string;
  titulo: string;
  competencia: string | null;
  prazo: string;
  dias: number;
  tem_link: boolean;
  situacao: SituacaoCurso;
  situacao_nome: string;
  entregue: boolean;
  atrasado: boolean;
  ultimo_envio: EnvioCurso | null;
};

export type MeusCursos = {
  cursos: CursoResumo[];
  resumo: { nao_fez: number; recusados: number; conferir: number; aprovados: number; atrasados: number; pendentes: number; total: number };
  gestor: boolean;
  trava_portal: boolean;
  tamanho_maximo: number;
  extensoes: string;
};

export type CursoDetalhe = CursoResumo & {
  orientacoes: string | null;
  link: string | null;
  envios: EnvioCurso[];
  pode_enviar: boolean;
  tamanho_maximo: number;
  extensoes: string;
  trava_portal: boolean;
  caminho_web: string;
  mensagem?: string;
};

export type PessoaQuadro = { id: number; nome: string; situacao: SituacaoCurso; situacao_nome: string; entregue: boolean; envio: EnvioCurso | null };

export type LojaQuadro = { nome: string; geral: boolean; total: number; feitos: number; faltam: number; conferir: number; percentual: number; pessoas: PessoaQuadro[] };

export type QuadroGestao = {
  cursos: { id: number; titulo: string; prazo: string; tipo_nome: string }[];
  curso: { id: number; titulo: string; tipo: string; tipo_nome: string; prazo: string; vencido: boolean } | null;
  totais: { pessoas: number; entregues: number; conferir: number; aprovados: number; recusados: number; nao_fez: number };
  percentual: number;
  lojas: LojaQuadro[];
  caminho_web: string;
  /** CSV do quadro (link assinado, 5 min). */
  planilha: string | null;
  superadmin: boolean;
};

export type ArquivoComprovante = { uri: string; nome: string; tipo: string; tamanho?: number };

export const cursos = {
  async meus() {
    const { data } = await api.get<MeusCursos>(`${BASE}/`);
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<CursoDetalhe>(`${BASE}/${id}/`);
    return data;
  },
  async enviarComprovante(id: number, arquivo: ArquivoComprovante) {
    const corpo = new FormData();
    // React Native aceita {uri, name, type} no FormData.
    corpo.append('arquivo', { uri: arquivo.uri, name: arquivo.nome, type: arquivo.tipo } as unknown as Blob);
    const { data } = await api.post<CursoDetalhe>(`${BASE}/${id}/comprovante/`, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
    return data;
  },
  async gestao(curso?: number) {
    const { data } = await api.get<QuadroGestao>(`${BASE}/gestao/`, { params: curso ? { curso } : undefined });
    return data;
  },
};

// ── Gestão e histórico ──────────────────────────────────────────────────────

export type TipoCurso = 'FOCO' | 'CAPACITACAO';

export type CursoGestao = {
  id: number;
  tipo: TipoCurso;
  tipo_nome: string;
  titulo: string;
  orientacoes: string;
  link: string;
  /** AAAA-MM */
  competencia: string | null;
  prazo: string | null;
  publicado: boolean;
  vencido: boolean;
  criado_em: string | null;
};

export type Opcao = { valor: string; rotulo: string };

export type DadosCurso = { tipo: TipoCurso; titulo: string; orientacoes: string; link: string; prazo: string; competencia: string; publicado: boolean };

export type PessoaCapacitacao = { id: number; nome: string; loja: string; marcado: boolean; com_envio: boolean };

export type LojaCobranca = { setor: { id: number; nome: string }; tem_grupo: boolean; pessoas: number; texto: string };

export type Cobranca = {
  curso: CursoGestao | null;
  cursos: { id: number; titulo: string; prazo: string }[];
  todos_cursos: { id: number; titulo: string; prazo: string }[];
  lojas: LojaCobranca[];
  sem_loja: number;
  com_grupo: number;
  /** O que falta configurar no servidor para o WhatsApp sair (vazio = pronto). */
  sem_canal: string[];
  automatica: { ligada: boolean; hora: string | null; dias: string[] };
  historico: { id: number; setor: string | null; pessoas: number; origem: string; enviado: boolean | null; detalhe: string | null; por: string | null; em: string | null; cursos: string[] }[];
  superadmin: boolean;
};

export type EnvioCurto = { id: number; status: string; status_nome: string; enviado_em: string | null; revisado_em: string | null; observacao: string | null; url: string | null };

export type ResumoCurso = {
  total: number;
  aprovados: number;
  conferir: number;
  recusados: number;
  nao_fez: number;
  entregues: number;
  no_prazo: number;
  depois_do_prazo: number;
  reenvios: number;
  conclusao: number;
  adesao: number;
  pontualidade: number;
  conferidos: number;
  espera_media: string;
};

export type Historico = {
  gestor: boolean;
  modo: 'meu' | 'todos';
  tipos: Opcao[];
  meu?: { total: number; aprovados: number; conferir: number; faltou: number; no_prazo: number; conclusao: number };
  linhas?: { curso: CursoGestao; situacao: SituacaoCurso; situacao_nome: string; tentativas: number; no_prazo: boolean | null; envio: EnvioCurto | null }[];
  itens?: { curso: CursoGestao; resumo: ResumoCurso }[];
  pagina?: number;
  tem_mais?: boolean;
  total?: number;
};

export type Analitico = {
  curso: CursoGestao;
  encerrado: boolean;
  resumo: ResumoCurso;
  lojas: { nome: string; total: number; aprovados: number; entregues: number; faltou: number; conclusao: number }[];
  linhas: { pessoa: { id: number; nome: string }; loja: string; situacao: SituacaoCurso; situacao_nome: string; tentativas: number; no_prazo: boolean | null; envio: EnvioCurto | null }[];
  planilha: string;
};

export const cursosGestao = {
  async cursos() {
    const { data } = await api.get<{ cursos: CursoGestao[]; tipos: Opcao[]; superadmin: boolean; trava_portal: boolean; hoje: string }>(`${BASE}/gestao/cursos/`);
    return data;
  },
  async curso(id: number) {
    const { data } = await api.get<CursoGestao & { tipos: Opcao[]; atribuidos: number | null; caminho_web: string }>(`${BASE}/gestao/cursos/${id}/`);
    return data;
  },
  async salvarCurso(id: number | null, d: DadosCurso) {
    const { data } = await api.post<{ mensagem: string; curso: CursoGestao | null }>(id ? `${BASE}/gestao/cursos/${id}/` : `${BASE}/gestao/cursos/`, d);
    return data;
  },
  async capacitacao(id: number) {
    const { data } = await api.get<{ curso: CursoGestao; pessoas: PessoaCapacitacao[] }>(`${BASE}/gestao/cursos/${id}/capacitacao/`);
    return data;
  },
  async salvarCapacitacao(id: number, colaboradores: number[]) {
    const { data } = await api.post<{ mensagem: string; marcados: number[] }>(`${BASE}/gestao/cursos/${id}/capacitacao/`, { colaboradores });
    return data;
  },
  async revisar(id: number, acao: 'aprovar' | 'recusar', observacao = '') {
    const { data } = await api.post<{ mensagem: string }>(`${BASE}/gestao/comprovantes/${id}/revisar/`, { acao, observacao });
    return data;
  },
  async aprovarLote(comprovantes: number[]) {
    const { data } = await api.post<{ mensagem: string }>(`${BASE}/gestao/aprovar-lote/`, { comprovantes });
    return data;
  },
  async cobranca(curso?: number) {
    const { data } = await api.get<Cobranca>(`${BASE}/gestao/cobrar/`, { params: curso ? { curso } : undefined });
    return data;
  },
  async cobrar(curso: number | undefined, setores: number[]) {
    const { data } = await api.post<{ mensagem: string }>(`${BASE}/gestao/cobrar/`, { curso: curso ?? '', setores });
    return data;
  },
  async historico(f: { ver?: 'meu' | 'todos'; q?: string; tipo?: string }, pagina: number) {
    const { data } = await api.get<Historico>(`${BASE}/historico/`, { params: { ...f, q: f.q || undefined, tipo: f.tipo || undefined, pagina } });
    return data;
  },
  async analitico(id: number) {
    const { data } = await api.get<Analitico>(`${BASE}/historico/${id}/`);
    return data;
  },
};

