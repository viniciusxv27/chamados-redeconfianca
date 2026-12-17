/** Impulso: chamadas a /api/mobile/v1/m/impulso/ e os formatos que voltam. */
import { api } from '../api';

const BASE = '/m/impulso';

export type PessoaImpulso = { id: number; nome: string; primeiro_nome: string; foto: string | null };

export type StatusMeta = 'A_FAZER' | 'EM_ANDAMENTO' | 'ENTREGUE' | 'CONCLUIDA';
export type PrioridadeMeta = 'BAIXA' | 'MEDIA' | 'ALTA' | 'CRITICA';

export type Faixa = { nome: string; rotulo: string; regra: string; cor: string; premiada: boolean };

export type Periodo = { inicio: string; fim: string; rotulo: string; em_conferencia: boolean };

export type Pontuacao = {
  percentual: number;
  total: number;
  maximo: number;
  pontos_sem_oportunidade: number;
  faixa: Faixa;
  blocos: { nome: string; cor: string; valor: number; maximo: number; pct: number }[];
  linhas: { bloco: string; item: string; pontos: number; maximo: number; info: string }[];
};

export type ResumoImpulso = {
  periodo: Periodo;
  minha: Pontuacao;
  faixas: Faixa[];
  metas: { abertas: number; atrasadas: number; vencem_hoje: number; entregues: number };
  para_avaliar: number;
  convites: number;
  solicitacoes_pendentes: number;
  is_gestor: boolean;
  no_ranking: boolean;
  e_superadmin: boolean;
  no_portal: FuncaoNoPortal[];
};

/** Tela do Impulso que o app abre do portal (dentro do app), com a régua de quem vê. */
export type FuncaoNoPortal = { grupo: string; titulo: string; texto: string; icone: string; caminho: string };

export type LinhaRanking = {
  posicao: number;
  id: number;
  nome: string;
  foto: string | null;
  percentual: number;
  faixa: Faixa;
  confiar: number;
  conectar: number;
  inovar: number;
  total: number;
  empatou: boolean;
  /** Os critérios do desempate (impulso.scoring.chave_do_ranking): menos ajustes → mais metas → mais ideias. */
  desempate?: { ajustes: number | null; metas_concluidas: number; ideias_aprovadas: number } | null;
  sou_eu: boolean;
};

export type Ranking = { periodo: Periodo; calculado_em: string; minha_posicao: number | null; total: number; linhas: LinhaRanking[] };

export type CardMeta = {
  id: number;
  titulo: string;
  status: StatusMeta;
  status_nome: string;
  prioridade: PrioridadeMeta;
  prioridade_nome: string;
  prazo: string | null;
  dias_para_o_prazo: number | null;
  atrasado: boolean;
  recorrente: boolean;
  colaborador: PessoaImpulso | null;
  gestor: PessoaImpulso | null;
  em_parceria: boolean;
  feitos: number;
  total_itens: number;
  novidades: { comentarios: number; anexos: number; itens: number; entregue: boolean };
  tem_novidade: boolean;
  nota: number | null;
  /** "Concluída em 14/12 às 14:32" (ou "Entregue em …"); a dica traz a entrega e a avaliação. */
  hora_conclusao?: { texto: string; dica: string } | null;
  pode_mover: boolean;
};

export type Coluna = {
  status: StatusMeta;
  rotulo: string;
  total: number;
  restantes: number;
  metas: CardMeta[];
  grupos: { chave: string; titulo: string; ids: number[] }[] | null;
};

export type Convite = {
  id: number;
  meta: { id: number; titulo: string; prazo: string | null };
  dono: PessoaImpulso | null;
  convidado_por: PessoaImpulso | null;
  mensagem: string | null;
};

export type Kanban = {
  colunas: Coluna[];
  convites: Convite[];
  is_gestor: boolean;
  filtros: {
    mes: string;
    q: string;
    colaborador: number | null;
    criadas_por_mim: boolean;
    meses: { valor: string; rotulo: string }[];
    colaboradores: { id: number; nome: string }[] | null;
  };
  url_web: string;
};

export type FiltroKanban = { mes: string; q?: string; colaborador?: number | null; criadasPorMim?: boolean };

export type ComentarioMeta = { id: number; autor: PessoaImpulso | null; texto: string; criado_em: string; sou_eu: boolean; pode_excluir?: boolean };

export type DetalheMeta = {
  id: number;
  titulo: string;
  descricao: string;
  descricao_foto: string | null;
  descricao_audio: string | null;
  status: StatusMeta;
  status_nome: string;
  prioridade: PrioridadeMeta;
  prioridade_nome: string;
  prazo: string | null;
  atrasado: boolean;
  recorrencia: string;
  recorrencia_nome: string;
  apenas_dias_uteis: boolean;
  aprovacao: 'APROVADA' | 'PENDENTE' | 'RECUSADA';
  aprovacao_nome: string;
  motivo_recusa: string | null;
  colaborador: PessoaImpulso | null;
  gestor: PessoaImpulso | null;
  criado_por: PessoaImpulso | null;
  criado_em: string;
  participantes: PessoaImpulso[];
  parcerias: { id: number; convidado: PessoaImpulso | null; convidado_por: PessoaImpulso | null; status: string; status_nome: string; mensagem: string | null }[];
  meu_convite: { id: number; convidado_por: PessoaImpulso | null; mensagem: string | null } | null;
  itens: { id: number; texto: string; concluido: boolean; concluido_por: PessoaImpulso | null; concluido_em: string | null }[];
  feitos: number;
  anexos: { id: number; nome: string; tipo: 'ARQUIVO' | 'LINK'; url: string | null; enviado_por: PessoaImpulso | null; enviado_em: string; pode_mexer: boolean }[];
  comentarios: ComentarioMeta[];
  entrega_link: string | null;
  entregue_em: string | null;
  avaliacao: {
    nota_qualidade: number;
    nota_prazo: number;
    media: number;
    comentario: string | null;
    avaliado_por: PessoaImpulso | null;
    avaliado_em: string | null;
  } | null;
  pode_mover: boolean;
  status_possiveis: StatusMeta[];
  pode_marcar_itens: boolean;
  pode_comentar: boolean;
  pode_avaliar: boolean;
  pode_editar: boolean;
  pode_excluir: boolean;
  pode_duplicar: boolean;
  pode_solicitar_duplicacao: boolean;
  pode_decidir: boolean;
  pode_cancelar_solicitacao: boolean;
  pode_chamar_parceiro: boolean;
  pode_editar_participantes: boolean;
  pode_adicionar_item: boolean;
  pode_mexer_itens: boolean;
  pode_anexar: boolean;
  pode_entregar: boolean;
  sou_ponto_focal: boolean;
  solicitada_por: PessoaImpulso | null;
  decidida_por: PessoaImpulso | null;
  decidida_em: string | null;
  duplicada_de: { id: number; titulo: string } | null;
  ideia_de_origem: { id: number; tipo: string; impacto: string } | null;
  chamado_suporte: number | null;
  tarefa_origem: { id: number; titulo: string } | null;
  proxima_ocorrencia: { id: number; prazo: string | null } | null;
  numero_da_ocorrencia: number;
  url_web: string;
};

function paramsDoFiltro(f: FiltroKanban) {
  return {
    mes: f.mes,
    q: f.q || undefined,
    colaborador: f.colaborador || undefined,
    criadas_por_mim: f.criadasPorMim ? '1' : undefined,
  };
}

export const impulso = {
  async resumo() {
    const { data } = await api.get<ResumoImpulso>(`${BASE}/resumo/`);
    return data;
  },
  async ranking() {
    // A conta do ranking é pesada no portal na primeira vez do mês (depois fica pronta por 3 min).
    const { data } = await api.get<Ranking>(`${BASE}/ranking/`, { timeout: 90000 });
    return data;
  },
  async kanban(f: FiltroKanban) {
    const { data } = await api.get<Kanban>(`${BASE}/metas/`, { params: paramsDoFiltro(f) });
    return data;
  },
  async maisConcluidas(f: FiltroKanban, inicio: number) {
    const { data } = await api.get<{ metas: CardMeta[]; proximo: number; restantes: number }>(`${BASE}/metas/concluidas/`, {
      params: { ...paramsDoFiltro(f), inicio },
    });
    return data;
  },
  async meta(id: number) {
    const { data } = await api.get<DetalheMeta>(`${BASE}/metas/${id}/`);
    return data;
  },
  async mover(id: number, status: StatusMeta) {
    const { data } = await api.post<{ meta: DetalheMeta; proxima: string | null }>(`${BASE}/metas/${id}/status/`, { status });
    return data;
  },
  async marcarItem(itemId: number) {
    const { data } = await api.post<{ id: number; concluido: boolean; feitos: number; total: number }>(`${BASE}/metas/itens/${itemId}/marcar/`);
    return data;
  },
  async comentar(id: number, mensagem: string) {
    const { data } = await api.post<ComentarioMeta>(`${BASE}/metas/${id}/comentarios/`, { mensagem });
    return data;
  },
  async avaliar(id: number, notas: { nota_qualidade: number; nota_prazo: number; comentario?: string }) {
    const { data } = await api.post<{ mensagem: string; meta: DetalheMeta }>(`${BASE}/metas/${id}/avaliar/`, notas);
    return data;
  },
  async responderConvite(id: number, resposta: 'aceitar' | 'recusar') {
    const { data } = await api.post<{ id: number; status: string; meta_id: number; mensagem: string }>(`${BASE}/convites/${id}/responder/`, { resposta });
    return data;
  },
};


// ── Lançar meta e as ações da tela da meta ───────────────────────────────────

export type PessoaEscolha = { id: number; nome: string; setor?: string | null };
export type Escolha = { valor: string; rotulo: string; ajuda?: string };

export type FormularioMeta = {
  ja_no_impulso: { meta_id: number | null; mensagem: string } | null;
  bloqueado?: boolean;
  mensagem_bloqueio?: string | null;
  sou_gestor: boolean;
  sou_superadmin: boolean;
  sou_adm_loja: boolean;
  eu: number;
  setor: string | null;
  colaboradores: PessoaEscolha[] | null;
  gestores: { id: number; nome: string; eu: boolean }[];
  gestores_do_setor: { id: number; nome: string }[];
  adms_lojas: PessoaEscolha[] | null;
  colegas_parceria: PessoaEscolha[];
  fora_da_area: Record<string, { area: string; adm_loja?: boolean; gestores?: { id: number; nome: string }[] }>;
  gestores_da_area_sa: Record<string, { id: number; nome: string }[]>;
  /** Quem cria com o gestor travado: {colaborador: gestor responsável dele} (vazio para os outros). */
  gestor_auto?: Record<string, { id: number; nome: string }>;
  prioridades: Escolha[];
  prioridade_padrao: string;
  recorrencias: Escolha[];
  hoje: string;
  tarefa: { id: number; titulo: string; reuniao: string | null } | null;
  preenchido: { titulo: string; descricao: string; prazo: string | null };
  preencher_colaborador: number | null;
};

export type ArquivoLocal = { uri: string; nome: string; tipo: string; tamanho?: number };

export type NovaMeta = {
  titulo: string;
  descricao: string;
  prazo: string;
  prioridade: string;
  recorrencia: string;
  apenas_dias_uteis: boolean;
  colaborador?: number | null;
  gestor?: number | null;
  gestor_aprovador?: number | null;
  precisa_aprovacao?: 'sim' | 'nao';
  enviar_aprovacao?: boolean;
  participantes: number[];
  parceiros: number[];
  itens: string[];
  tarefa?: number | null;
  criar_outra?: boolean;
  foto?: ArquivoLocal | null;
  audio?: ArquivoLocal | null;
};

export type MetaCriada = { meta_id: number; aprovacao: string; mensagem: string; avisos: string[]; criar_outra: boolean };
/** 409: a tarefa da reunião já está no Impulso da pessoa. */
export type MetaJaExiste = { erro: string; meta_id: number | null };

export type FormularioEdicao = {
  id: number;
  titulo: string;
  descricao: string;
  prazo: string | null;
  prioridade: string;
  recorrencia: string;
  apenas_dias_uteis: boolean;
  descricao_foto: string | null;
  descricao_audio: string | null;
  manda_no_prazo: boolean;
  corrige_cadastro: boolean;
  sou_ponto_focal: boolean;
  sou_dono_so_texto: boolean;
  ideia_de_origem: { id: number; tipo: string } | null;
  prioridades: Escolha[];
  recorrencias: Escolha[];
};

export type EdicaoMeta = {
  titulo: string;
  descricao: string;
  prazo?: string;
  prioridade?: string;
  recorrencia?: string;
  apenas_dias_uteis?: boolean;
  tirar_foto?: boolean;
  tirar_audio?: boolean;
  foto?: ArquivoLocal | null;
  audio?: ArquivoLocal | null;
};

export type RespostaAcao = { mensagem: string; avisos?: string[]; meta?: DetalheMeta };

export type PedidoDuplicacao = {
  gestores: { id: number; nome: string }[];
  gestor_padrao: number | null;
  titulo_sugerido: string;
  prazo_sugerido: string;
  hoje: string;
  passos: string[];
  ja_pedida: number | null;
};

export type LinhaSolicitacao = {
  id: number;
  titulo: string;
  prazo: string | null;
  prioridade: PrioridadeMeta;
  prioridade_nome: string;
  colaborador: PessoaImpulso | null;
  gestor: PessoaImpulso | null;
  solicitada_por: PessoaImpulso | null;
  duplicada_de: { id: number; titulo: string } | null;
  decide_aqui: boolean;
  pode_cancelar: boolean;
  motivo_recusa: string | null;
  decidida_por: PessoaImpulso | null;
  decidida_em: string | null;
};

export type Solicitacoes = { titulo: string; is_gestor: boolean; pendentes: LinhaSolicitacao[]; recusadas: LinhaSolicitacao[] };

// ── Conectar ─────────────────────────────────────────────────────────────────

export type ConclusaoConectar = {
  id: number;
  concluido: boolean;
  concluido_em: string | null;
  aprovacao: 'PENDENTE' | 'APROVADA' | 'RECUSADA';
  aprovacao_nome: string;
  observacao: string | null;
  video_concluido: boolean;
};

export type CartaoConteudo = {
  id: number;
  titulo: string;
  tipo: 'CURSO' | 'VIDEO' | 'POP';
  rotulo: string;
  grupo: 'CURSO' | 'POP_VIDEO';
  obrigatorio: boolean;
  exige_entrega: boolean;
  inicio: string | null;
  fim: string | null;
  no_periodo: boolean;
  minha_conclusao: ConclusaoConectar | null;
  /**
   * O status que o card mostra (como o portal desde 04/12/2026): conteúdo dirigido a outras pessoas mostra o delas
   * (``quem`` = primeiro nome; vários destinatários = "x/y concluíram"); ``quem`` nulo = o meu.
   */
  status_card?: { estado: 'aprovado' | 'recusado' | 'aguardando' | 'falta_concluir' | 'pendente' | 'equipe'; quem: string | null; total: number; aprovados: number; aguardando: number } | null;
};

/** Curso: o que aprendeu, o que vai implementar no dia a dia e a nota (0 a 10). */
export type RelatoCurso = { aprendizado: string; aplicacao: string | null; nota_curso: number | null };

export type ItemEntrega = { id: number | null; nome: string; especie: 'link' | 'video' | 'imagem' | 'documento'; link: string | null; pode_remover: boolean };

export type DetalheConteudo = CartaoConteudo & {
  descricao: string;
  link_externo: string | null;
  documento: string | null;
  video: string | null;
  video_reproduzivel: boolean;
  meus_itens: ItemEntrega[];
  pode_mexer_na_entrega: boolean;
  pode_concluir: boolean;
  /** Curso pede relato e nota para concluir (mínimo de caracteres em cada texto). */
  pede_relato_curso?: boolean;
  minimo_relato_curso?: number;
  relato_curso?: RelatoCurso | null;
  url_web: string;
};

export type Conectar = { is_gestor: boolean; cursos: CartaoConteudo[]; videos_pops: CartaoConteudo[]; a_conferir: number; aguardando: number; recusadas: number };

export type LinhaConferencia = {
  id: number;
  pessoa: PessoaImpulso | null;
  loja: string | null;
  conteudo: { id: number; titulo: string; rotulo: string };
  quando: string | null;
  aprovacao: 'PENDENTE' | 'APROVADA' | 'RECUSADA';
  aprovacao_nome: string;
  observacao: string | null;
  decidida_por: PessoaImpulso | null;
  decidida_em: string | null;
  itens: ItemEntrega[];
  pode_decidir: boolean;
  video_ok: boolean;
  relato_curso?: RelatoCurso | null;
};

export type Conferencia = { linhas: LinhaConferencia[]; contagem: Record<string, number>; status: string };

// ── Inovar ───────────────────────────────────────────────────────────────────

export type IdeiaImpulso = {
  id: number;
  tipo: 'MELHORIA' | 'PROJETO';
  tipo_nome: string;
  status: 'NOVA' | 'EM_ANALISE' | 'APROVADA' | 'ARQUIVADA';
  status_nome: string;
  descricao: string;
  setor_impacto: string;
  motivo: string;
  como_funciona_hoje: string | null;
  como_deveria_ser: string | null;
  resposta_gestor: string | null;
  criado_em: string;
  minha: boolean;
  autor: PessoaImpulso | null;
  equipe: PessoaImpulso[];
  sou_participante: boolean;
  executor: PessoaImpulso | null;
  prazo: string | null;
  meta_gerada: number | null;
  anexos: { id: number; nome: string; url: string | null }[];
  pode_editar: boolean;
  url_editar: string;
};

export type Inovar = {
  is_gestor: boolean;
  ve_autoria: boolean;
  pode_adm: boolean;
  total: number;
  ideias: IdeiaImpulso[];
  nao_decididas: number | null;
  status: Escolha[];
  tipos: Escolha[];
  executores: { id: number; nome: string }[] | null;
};

export type NovaIdeia = {
  tipo: 'MELHORIA' | 'PROJETO';
  descricao: string;
  setor_impacto: string;
  motivo: string;
  como_funciona_hoje?: string;
  como_deveria_ser?: string;
  participantes: number[];
  anexos: ArquivoLocal[];
};

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000 };

function anexar(corpo: FormData, campo: string, arquivo: ArquivoLocal) {
  // React Native aceita {uri, name, type} no FormData.
  corpo.append(campo, { uri: arquivo.uri, name: arquivo.nome, type: arquivo.tipo } as unknown as Blob);
}

/** Corpo do formulário: listas repetem o campo (como o <form> do portal). */
function formulario(campos: Record<string, string | number | boolean | null | undefined | (string | number)[]>) {
  const corpo = new FormData();
  for (const [chave, valor] of Object.entries(campos)) {
    if (valor == null) continue;
    if (Array.isArray(valor)) valor.forEach((v) => corpo.append(chave, String(v)));
    else corpo.append(chave, typeof valor === 'boolean' ? (valor ? '1' : '') : String(valor));
  }
  return corpo;
}

export const impulsoMetas = {
  async formulario(params: { tarefa?: number | null; colaborador?: number | null }) {
    const { data } = await api.get<FormularioMeta>(`${BASE}/metas/nova/`, {
      params: { tarefa: params.tarefa || undefined, colaborador: params.colaborador || undefined },
    });
    return data;
  },
  async criar(m: NovaMeta): Promise<MetaCriada | (MetaJaExiste & { conflito: true })> {
    const { foto, audio, ...campos } = m;
    const corpo = formulario({ ...campos });
    if (foto) anexar(corpo, 'descricao_foto', foto);
    if (audio) anexar(corpo, 'descricao_audio', audio);
    const r = await api.post<MetaCriada | MetaJaExiste>(`${BASE}/metas/nova/`, corpo, {
      ...MULTIPART,
      // 409 = a tarefa da reunião já está no Impulso da pessoa: a tela leva até a meta.
      validateStatus: (s) => (s >= 200 && s < 300) || s === 409,
    });
    if (r.status === 409) return { ...(r.data as MetaJaExiste), conflito: true };
    return r.data as MetaCriada;
  },
  async formularioEdicao(id: number) {
    const { data } = await api.get<FormularioEdicao>(`${BASE}/metas/${id}/editar/`);
    return data;
  },
  async editar(id: number, e: EdicaoMeta) {
    const { foto, audio, ...campos } = e;
    const corpo = formulario({ ...campos });
    if (foto) anexar(corpo, 'descricao_foto', foto);
    if (audio) anexar(corpo, 'descricao_audio', audio);
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/editar/`, corpo, MULTIPART);
    return data;
  },
  async excluir(id: number) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/excluir/`);
    return data;
  },
  async decidir(id: number, decisao: 'aprovar' | 'recusar', motivo?: string) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/decidir/`, { decisao, motivo_recusa: motivo ?? '' });
    return data;
  },
  async cancelarSolicitacao(id: number) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/cancelar-solicitacao/`);
    return data;
  },
  async entregar(id: number, link: string) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/entregar/`, { entrega_link: link });
    return data;
  },
  async duplicar(id: number, colaborador: number) {
    const { data } = await api.post<{ meta_id: number; mensagem: string }>(`${BASE}/metas/${id}/duplicar/`, { colaborador });
    return data;
  },
  async pedidoDuplicacao(id: number) {
    const { data } = await api.get<PedidoDuplicacao>(`${BASE}/metas/${id}/duplicar/solicitar/`);
    return data;
  },
  async pedirDuplicacao(id: number, p: { titulo: string; prazo: string; gestor: number }) {
    const { data } = await api.post<{ meta_id: number; mensagem: string; avisos: string[] }>(`${BASE}/metas/${id}/duplicar/solicitar/`, p);
    return data;
  },
  async novoItem(id: number, texto: string) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/itens/`, { texto });
    return data;
  },
  async editarItem(itemId: number, texto: string) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/itens/${itemId}/editar/`, { texto });
    return data;
  },
  async excluirItem(itemId: number) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/itens/${itemId}/excluir/`);
    return data;
  },
  async reordenar(id: number, ordem: number[]) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/itens/reordenar/`, { ordem });
    return data;
  },
  async anexar(id: number, a: { titulo?: string; url?: string; arquivo?: ArquivoLocal | null }) {
    const corpo = formulario({ titulo: a.titulo ?? '', url: a.url ?? '' });
    if (a.arquivo) anexar(corpo, 'arquivo', a.arquivo);
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/anexos/`, corpo, MULTIPART);
    return data;
  },
  async editarAnexo(id: number, anexoId: number, a: { titulo: string; url?: string }) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/anexos/${anexoId}/editar/`, { titulo: a.titulo, url: a.url ?? '' });
    return data;
  },
  async excluirAnexo(id: number, anexoId: number) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/anexos/${anexoId}/excluir/`);
    return data;
  },
  async pessoas(id: number, para: 'participantes' | 'parceiros' | 'duplicar') {
    const { data } = await api.get<{ pessoas: PessoaEscolha[]; escolhidos: number[] }>(`${BASE}/metas/${id}/pessoas/`, { params: { para } });
    return data;
  },
  async responsaveis(id: number, participantes: number[]) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/responsaveis/`, { participantes });
    return data;
  },
  async chamarParceiros(id: number, parceiros: number[]) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/${id}/parceiros/`, { parceiros });
    return data;
  },
  async excluirComentario(comentarioId: number) {
    const { data } = await api.post<RespostaAcao>(`${BASE}/metas/comentarios/${comentarioId}/excluir/`);
    return data;
  },
  async solicitacoes() {
    const { data } = await api.get<Solicitacoes>(`${BASE}/metas/solicitacoes/`);
    return data;
  },
};

export const impulsoConectar = {
  async lista() {
    const { data } = await api.get<Conectar>(`${BASE}/conectar/`);
    return data;
  },
  async conteudo(id: number) {
    const { data } = await api.get<DetalheConteudo>(`${BASE}/conectar/${id}/`);
    return data;
  },
  async entregar(id: number, e: { url?: string; titulo?: string; arquivos?: ArquivoLocal[] }) {
    const corpo = formulario({ url: e.url ?? '', titulo: e.titulo ?? '' });
    (e.arquivos ?? []).forEach((a) => anexar(corpo, 'arquivos', a));
    const { data } = await api.post<{ mensagem: string; conteudo: DetalheConteudo }>(`${BASE}/conectar/${id}/entregas/`, corpo, MULTIPART);
    return data;
  },
  async removerItem(entregaId: number) {
    const { data } = await api.post<{ mensagem: string; conteudo: DetalheConteudo }>(`${BASE}/conectar/entregas/${entregaId}/remover/`);
    return data;
  },
  /** Curso manda o relato junto: {aprendizado, aplicacao, nota_curso (0 a 10)}. */
  async concluir(id: number, relato?: { aprendizado: string; aplicacao: string; nota_curso: number | null }) {
    const { data } = await api.post<{ mensagem: string; conteudo: DetalheConteudo }>(`${BASE}/conectar/${id}/concluir/`, relato ?? {});
    return data;
  },
  async conferencia(status: string) {
    const { data } = await api.get<Conferencia>(`${BASE}/conectar/conferir/`, { params: { status } });
    return data;
  },
  async decidir(conclusaoId: number, decisao: 'aprovar' | 'recusar', observacao?: string) {
    const { data } = await api.post<{ id: number; aprovacao: string; aprovacao_nome: string; mensagem: string }>(
      `${BASE}/conectar/conclusoes/${conclusaoId}/decidir/`,
      { decisao, observacao: observacao ?? '' },
    );
    return data;
  },
};

export const impulsoInovar = {
  async lista(f: { status?: string; tipo?: string }) {
    const { data } = await api.get<Inovar>(`${BASE}/inovar/`, { params: { status: f.status || undefined, tipo: f.tipo || undefined } });
    return data;
  },
  async pessoas() {
    const { data } = await api.get<{ pessoas: PessoaEscolha[]; max_participantes: number; max_anexos: number }>(`${BASE}/inovar/pessoas/`);
    return data;
  },
  async enviar(i: NovaIdeia) {
    const { anexos, ...campos } = i;
    const corpo = formulario({ ...campos });
    anexos.forEach((a) => anexar(corpo, 'anexos', a));
    const { data } = await api.post<{ id: number; mensagem: string }>(`${BASE}/inovar/nova/`, corpo, MULTIPART);
    return data;
  },
  async decidir(id: number, d: { status: string; resposta_gestor?: string; executor?: number | null; prazo?: string }) {
    const { data } = await api.post<{ mensagem: string; ideia: IdeiaImpulso }>(`${BASE}/inovar/${id}/decidir/`, d);
    return data;
  },
};
