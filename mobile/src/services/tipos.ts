/** Formatos que a API /api/mobile/v1/ devolve (api_mobile/dados.py no Django). */

export type Pessoa = {
  id: number;
  nome: string;
  primeiro_nome: string;
  foto: string | null;
  setor: string | null;
};

export type Usuario = Pessoa & {
  email: string;
  cargo: string | null;
  telefone: string | null;
  hierarquia: string;
  hierarquia_nome: string;
  superadmin: boolean;
  tema: 'light' | 'dark';
  setores: string[];
};

export type Bloqueio = {
  tipo: 'ferias' | 'jornada' | 'curso' | 'trilha' | 'cadastro';
  titulo: string;
  mensagem: string;
  caminho_web: string;
};

export type StatusChamado =
  | 'ABERTO'
  | 'EM_ANDAMENTO'
  | 'RESOLVIDO'
  | 'AGUARDANDO_APROVACAO'
  | 'FECHADO'
  | 'ENCERRADO_SEM_SOLUCAO'
  | 'REABERTO'
  | 'REJEITADO';

export type Prioridade = 'BAIXA' | 'MEDIA' | 'ALTA' | 'CRITICA';

export type ChamadoResumo = {
  id: number;
  titulo: string;
  status: StatusChamado;
  status_nome: string;
  prioridade: Prioridade;
  prioridade_nome: string;
  setor: string | null;
  categoria: string | null;
  solicitante: Pessoa | null;
  responsavel: Pessoa | null;
  criado_em: string;
  atualizado_em: string;
  prazo: string | null;
  atrasado: boolean;
  em_aberto: boolean;
};

export type Comentario = {
  id: number;
  texto: string;
  tipo: string;
  tipo_nome: string;
  autor: Pessoa | null;
  criado_em: string;
  sou_eu: boolean;
  /** Quem escreveu e quem responde pelo chamado apagam (fica no histórico). */
  pode_excluir?: boolean;
  excluido?: boolean;
  excluido_info?: string | null;
};

export type Anexo = {
  id: number;
  nome: string;
  tamanho: number;
  tipo: string;
  url: string | null;
  enviado_em: string;
  enviado_por?: string | null;
  pode_apagar?: boolean;
};

/** O que a pessoa pode fazer no chamado (as condições do detalhe da web). */
export type AcoesChamado = {
  assumir: boolean;
  atribuir: boolean;
  anexar: boolean;
  etiquetar: boolean;
  prioridade: boolean;
  aprovar_solucao: boolean;
  resolver: boolean;
  encerrar_sem_solucao: boolean;
  reabrir: boolean;
  mudar_status: { valor: StatusChamado; rotulo: string }[];
  responder: boolean;
  editar: boolean;
  excluir: boolean;
  /** "Inserir despesa através deste chamado" (Contas a Pagar e Compras no Cartão; quem lança contas a pagar). */
  despesa?: { pode: boolean; ja: { id: number; rotulo: string; url_web: string } | null } | null;
  /** "Importar gasto no cartão" (Compras no Cartão de Crédito, cat. 99; quem gere/concilia cartões ou lança contas a pagar). */
  gasto_cartao?: { pode: boolean; ja: { id: number; final: string; cartao_id: number; url_web: string } | null } | null;
};

export type Etiqueta = { id: number; nome: string; cor: string | null };

export type Chamado = ChamadoResumo & {
  descricao: string;
  solucao: string | null;
  local: string | null;
  responsavel_local?: string | null;
  telefone?: string | null;
  setor_id?: number;
  categoria_id?: number | null;
  motivo_encerramento?: string | null;
  detalhe_encerramento?: string | null;
  auxiliares: Pessoa[];
  tags: (Omit<Etiqueta, 'id'> & { id?: number })[];
  comentarios: Comentario[];
  anexos: Anexo[];
  historico?: { id: number; de: string | null; para: string; observacao: string; quem: string | null; em: string }[];
  pode_comentar: boolean;
  acoes?: AcoesChamado;
  url_web: string;
};

/** Resposta das ações do chamado: o detalhe atualizado (null se a pessoa deixou de ver). */
export type RespostaAcaoChamado = { ok: true; mensagem: string; chamado: Chamado | null; avisos?: string[] };

export type OpcoesChamados = {
  setores: Opcao[];
  categorias: (Opcao & { setor_id: number })[];
  etiquetas: Etiqueta[];
  prioridades: { valor: Prioridade; rotulo: string }[];
  status: { valor: StatusChamado; rotulo: string }[];
  motivos_encerramento: { valor: string; rotulo: string }[];
  filtros_avancados: boolean;
  superadmin: boolean;
  url_exportar: string;
  url_historico: string;
};

export type PessoaBusca = Pessoa & { cargo?: string | null };

export type SituacaoComunicado = 'NAO_VISUALIZADO' | 'ESTOU_CIENTE' | 'ESTOU_COM_DUVIDA';

export type ComunicadoResumo = {
  id: number;
  titulo: string;
  cor_titulo: string | null;
  resumo: string;
  /** Texto do post no feed da home (até ~600 caracteres). */
  texto_feed: string;
  imagem: string | null;
  imagens: string[];
  /** Vídeo e PDF do comunicado: abrem no navegador do app. */
  anexos?: AnexoComunicado[];
  fixado: boolean;
  obrigatorio: boolean;
  autor: Pessoa | null;
  criado_em: string;
  curtidas: number;
  curti: boolean;
  situacao: SituacaoComunicado;
};

/** Anexo do comunicado: vídeo, PDF ou documento (Word/Excel, desde 09/12/2026); imagens vão no carrossel. */
export type AnexoComunicado = {
  id: number;
  tipo: 'video' | 'pdf' | 'documento' | 'imagem';
  nome: string;
  url: string;
  /** "Word", "Excel", "CSV", "PDF", "Vídeo" ou "Imagem". */
  rotulo?: string;
  /** Nome do arquivo como foi enviado (vazio nos antigos). */
  arquivo?: string;
  tamanho?: number | null;
};

export type Comunicado = ComunicadoResumo & {
  texto: string;
  /** Quem enviou e o SUPERADMIN editam e excluem. */
  pode_editar?: boolean;
  total_comentarios?: number;
  visualizacoes?: number;
  /** SUPERADMIN e quem enviou veem o status de cada destinatário. */
  pode_ver_destinatarios?: boolean;
  /** Quem só acompanha (enviou / SUPERADMIN fora da lista) não marca "Estou ciente". */
  sou_destinatario?: boolean;
};

export type SituacaoDestinatario = 'ESTOU_CIENTE' | 'ESTOU_COM_DUVIDA' | 'ABRIU' | 'NAO_ABRIU';

export type Destinatario = {
  pessoa: Pessoa & { cargo: string | null };
  situacao: SituacaoDestinatario;
  situacao_nome: string;
  aberto_em: string | null;
  respondido_em: string | null;
};

export type PaginaDestinatarios = Pagina<Destinatario> & {
  contagem: { ciente: number; duvida: number; abriu: number; nao_abriu: number; total: number };
  situacoes: { valor: '' | SituacaoDestinatario; rotulo: string }[];
  url_csv: string;
};

export type Notificacao = {
  id: string;
  titulo: string;
  mensagem: string;
  tipo: string;
  lida: boolean;
  criada_em: string;
  link: string | null;
};

export type Pagina<T> = { resultados: T[]; pagina: number; total: number; tem_mais: boolean };

export type Inicio = {
  usuario: Usuario;
  chamados: {
    abertos_por_mim: number;
    comigo: number;
    aguardando_minha_aprovacao: number;
    atrasados: number;
  };
  chamados_recentes: ChamadoResumo[];
  comunicados_fixados: ComunicadoResumo[];
  comunicados: ComunicadoResumo[];
  comunicados_obrigatorios: { id: number; titulo: string }[];
  notificacoes_nao_lidas: number;
  /** Reconhecimento: os 12 mais recentes (a faixa da home do portal). */
  elogios: Elogio[];
  total_reconhecimentos?: number;
  /** "Bom dia" / "Boa tarde" / "Boa noite" pela hora do portal. */
  saudacao?: string;
  /** Só SUPERADMIN: popups e travas que deixaram de aparecer para ele. */
  avisos_ocultos?: { titulo: string; texto: string; url: string | null; rotulo: string; bloqueante: boolean }[];
  /** Saldo C$ — só vem para quem vê no portal (fora PADRÃO/ADMINISTRATIVO/SUPERVISOR). */
  saldo_cs: string | null;
  pode_criar_comunicado: boolean;
};

export type Elogio = {
  id: number;
  de: Pessoa | null;
  para_pessoa: Pessoa | null;
  para_setor: string | null;
  estrelas: number;
  comentario: string;
  criado_em: string;
  para_mim: boolean;
  url_web: string | null;
};

export type FiltroMural = '' | 'para_mim' | 'meu_setor' | 'que_fiz';

export type PaginaReconhecimentos = Pagina<Elogio> & {
  ver: FiltroMural;
  busca: string;
  /** Só na 1ª página. */
  numeros?: { total: number; no_mes: number; para_mim: number };
  filtros?: { valor: FiltroMural; rotulo: string }[];
};

export type Opcao = { id: number; nome: string };

/** Campo do formulário padronizado de abertura (tickets/formularios.py). */
export type CampoFormulario = {
  chave: string;
  rotulo: string;
  tipo: 'texto' | 'texto_longo' | 'numero' | 'data' | 'cpf_cnpj' | 'moeda' | 'selecao' | 'arquivo' | 'email' | 'telefone';
  obrigatorio: boolean;
  /** "chave=V1|V2": obrigatório só com uma dessas respostas no outro campo. */
  obrigatorio_quando: string;
  ajuda: string;
  opcoes: string[];
};
export type FormularioCategoria = { campos: CampoFormulario[]; orientacoes: string; permitir_modelo_antigo: boolean };
/** `formulario` null = a categoria abre no texto livre. */
export type Categoria = Opcao & { descricao_padrao: string; horas_solucao: number | null; formulario?: FormularioCategoria | null };

/** Um módulo do portal que a pessoa pode abrir (a API já filtrou pela regra de acesso). */
export type Modulo = { chave: string; rotulo: string; descricao: string; icone: string; cor: string; rota: string };

/** Cartão do Impulso na home (/m/impulso/home/ ← impulso/resumo_home.py do portal). */
export type DicaImpulso = { icone: string; tom: 'vermelho' | 'ambar' | 'azul' | 'laranja'; texto: string; url: string | null; pontos: string | null };
export type CartaoImpulsoHome = {
  mes: string;
  em_conferencia: boolean;
  percentual: number;
  total: number;
  maximo: number;
  faixa: { nome: string; cor: string; icone: string };
  proxima: { nome: string; falta: number } | null;
  posicao: number | null;
  participantes: number | null;
  blocos: { nome: string; cor: string; icone: string; pct: number; valor: number; max: number }[];
  metas: { abertas: number; atrasadas: number; vencem_hoje: number };
  dicas: DicaImpulso[];
};

/** Feed da rede (/social/ do portal). */
export type ComentarioSocial = { id: number; autor: Pessoa | null; texto: string; criado_em: string; pode_apagar: boolean };
export type PostSocial = {
  id: number;
  autor: Pessoa | null;
  tipo: 'IMAGEM' | 'VIDEO';
  midia: string | null;
  largura: number | null;
  altura: number | null;
  /** altura/largura em % (entre 52,36 e 125, como no portal). */
  proporcao: number;
  legenda: string;
  curtidas: number;
  curti: boolean;
  total_comentarios: number;
  comentarios: ComentarioSocial[];
  criado_em: string;
  pode_apagar: boolean;
};
export type PaginaSocial = { resultados: PostSocial[]; tem_mais: boolean; ultimo: number | null };

/** Comentários do comunicado (o detalhe da web). */
export type ComentarioComunicado = { id: number; autor: Pessoa | null; texto: string; criado_em: string; pode_apagar: boolean };

export type OpcoesComunicado = {
  grupos: { id: number; nome: string; membros: number }[];
  maximo_anexos: number;
  limites_mb: { imagem: number; video: number; pdf: number };
};

export type EdicaoComunicado = {
  id: number;
  titulo: string;
  cor_titulo: string;
  texto: string;
  para_todos: boolean;
  fixado: boolean;
  popup: boolean;
  obrigatorio: boolean;
  ativo_de: string | null;
  ativo_ate: string | null;
  pessoas: Pessoa[];
  total_destinatarios: number;
  imagem: string | null;
  /** Anexos atuais (dá para tirar e pôr na edição, como na web). */
  anexos?: AnexoComunicado[];
};

/** Perfil e conta (/n/perfil/). */
export type ItemPreferencia = { chave: string; rotulo: string; ligado: boolean };
export type PreferenciasNotificacao = {
  canais: ItemPreferencia[];
  tipos: ItemPreferencia[];
  silencio: { ligado: boolean; inicio: string; fim: string };
};
export type PerfilConta = {
  usuario: Usuario;
  editaveis: { email: string; telefone: string; disc: string; blusa: string; calca: string };
  cadastro: { cargo: string | null; admissao: string | null; setor: string | null };
  notificacoes: PreferenciasNotificacao;
  popup_experiencia: { ligado: boolean } | null;
  url_configuracoes: string;
  url_extrato_cs: string;
  url_ajuda: string;
};

export type DestinosReconhecimento = { pessoas: PessoaBusca[]; setores: Opcao[] };

/** Busca global (/n/busca/ ← core/busca.py do portal). */
export type ItemBusca = { titulo: string; sub: string; url: string; rota_app: string | null };
export type GrupoBusca = { titulo: string; icone: string; itens: ItemBusca[] };
