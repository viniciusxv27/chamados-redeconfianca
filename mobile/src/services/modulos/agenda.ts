/** Agenda: chamadas a /api/mobile/v1/m/agenda/ e os formatos que voltam. */
import { api } from '../api';

const BASE = '/m/agenda';

export type TipoEvento = 'event' | 'meeting' | 'call' | 'task' | 'reminder' | 'block';

export type Evento = {
  id: number;
  titulo: string;
  tipo: TipoEvento;
  tipo_nome: string;
  cor: string;
  inicio: string;
  fim: string;
  dia_inteiro: boolean;
  local: string | null;
  link: string | null;
  /** Sala de reunião do portal (/reunioes/N/sala/): abre no portal. */
  link_do_portal: boolean;
  privado: boolean;
  recorrente: boolean;
  sou_dono: boolean;
  dono: string | null;
};

export type PessoaAgenda = { id: number; nome: string; setor: string | null };

export type StatusConvite = 'pending' | 'accepted' | 'rejected';

export type DetalheEvento = Evento & {
  descricao: string | null;
  dono_pessoa: PessoaAgenda | null;
  participantes: (PessoaAgenda & { status: StatusConvite; status_nome: string; observacao: string | null })[];
  recorrencia_ate: string | null;
  recorrencia_pai: number | null;
  meu_convite: { id: number; status: StatusConvite; status_nome: string } | null;
  pode_responder: boolean;
  pode_editar: boolean;
  tarefa_id: number | null;
  transcricoes: { id: number; titulo: string; status_nome: string }[];
  url_web: string;
};

export type Semana = {
  inicio: string;
  fim: string;
  hoje: string;
  eventos: Evento[];
  /** Agenda de outra pessoa sem permissão de ver tudo: só os horários ocupados. */
  ocupados?: { inicio: string; fim: string }[];
  completa?: boolean;
  pessoa?: PessoaAgenda | null;
  convites_pendentes: number;
  solicitacoes_pendentes: number;
  url_web: string;
};

export type Opcoes = {
  eu: number;
  tipos: { valor: TipoEvento; rotulo: string }[];
  cores: { valor: string; rotulo: string }[];
  pessoas: PessoaAgenda[];
  grupos: { id: number; nome: string; membros: number[] }[];
};

export type CamposEvento = {
  titulo: string;
  descricao: string;
  inicio: string;
  fim: string;
  tipo: TipoEvento;
  cor: string;
  dia_inteiro: boolean;
  local: string;
  /** Fora do pedido = o portal mantém o link (sala da Chamada). */
  link?: string;
  privado: boolean;
  participantes: number[];
  repetir_semanal?: boolean;
  repetir_ate?: string;
};

export type ConviteEvento = { id: number; evento: Evento; convidado_em: string };

export type SolicitacaoReuniao = {
  id: number;
  titulo: string;
  descricao: string | null;
  tipo: string;
  tipo_nome: string;
  inicio: string;
  fim: string;
  local: string | null;
  solicitante: PessoaAgenda | null;
  criada_em: string;
};

export type StatusSolicitacao = 'pending' | 'accepted' | 'rejected' | 'cancelled';

export type SolicitacaoCompleta = SolicitacaoReuniao & {
  para: PessoaAgenda | null;
  status: StatusSolicitacao;
  status_nome: string;
  resposta: string | null;
  evento_id: number | null;
  enviada_por_mim: boolean;
  pode_cancelar: boolean;
  pode_responder: boolean;
};

export type Disponibilidade = {
  pessoa: PessoaAgenda;
  sou_eu: boolean;
  data: string;
  semana: string[];
  pode_ver_completa: boolean;
  livres: { inicio: string; fim: string }[];
  tipos: { valor: string; rotulo: string }[];
  url_web: string;
};

export type CamposSolicitacao = { titulo: string; descricao: string; tipo: string; inicio: string; fim: string; local: string };

export type Resposta = 'aceitar' | 'recusar';

export type StatusTranscricao = 'recording' | 'processing' | 'completed' | 'error';
export type Nivel = 'high' | 'medium' | 'low' | null;

export type TranscricaoResumo = {
  id: number;
  titulo: string;
  status: StatusTranscricao;
  status_nome: string;
  etapa: string | null;
  etapa_rotulo: string | null;
  progresso_pct: number;
  aguardando_nova_tentativa: boolean;
  proxima_tentativa_em: string | null;
  tentativas: number;
  erro: string | null;
  criada_em: string;
  duracao_segundos: number;
  dono: string | null;
  sou_dono: boolean;
  evento: { id: number; titulo: string } | null;
  resumo: string | null;
  acoes: number;
  decisoes: number;
  tarefas: number | null;
};

export type MetaCurta = { id: number; pendente: boolean; url_web: string };

export type TarefaTranscricao = {
  id: number;
  titulo: string;
  descricao: string;
  status: 'PENDING' | 'DOING' | 'DONE';
  status_nome: string;
  prioridade: 'LOW' | 'MEDIUM' | 'HIGH' | 'URGENT';
  prioridade_nome: string;
  prazo: string | null;
  responsavel: PessoaAgenda | null;
  impulso?: { minha_meta: MetaCurta | null; meta_do_responsavel: MetaCurta | null; enviar_para_responsavel_url: string | null };
};

/** No detalhe as decisões vêm como lista (na lista de transcrições é só a contagem). */
export type DetalheTranscricao = Omit<TranscricaoResumo, 'decisoes'> & {
  sentimento: string | null;
  sentimento_nome: string | null;
  tipo_detectado: string | null;
  tags: string[];
  participantes_identificados: string[];
  secoes: { titulo: string; conteudo: string; minutos: number | null; topicos: string[]; destaques: string[] }[];
  decisoes: { texto: string; contexto: string | null; impacto: Nivel }[];
  itens_acao: { texto: string; responsavel: string | null; prazo: string | null; prioridade: Nivel }[];
  riscos: { texto: string; mitigacao: string | null; responsavel: string | null; severidade: Nivel }[];
  lista_tarefas: TarefaTranscricao[];
  pode_atribuir: boolean;
  /** Quem criou ou o SUPERADMIN compartilha (pessoas ou link aberto, 09/12/2026). */
  pode_compartilhar?: boolean;
  compartilhada_com?: PessoaAgenda[];
  /** Link aberto (/agenda/t/<token>/): quem tiver o endereço lê, sem login, até desligar. */
  link_aberto?: { ativo: boolean; url: string | null; acessos: number; ligado_em: string | null } | null;
  impulso: { sou_gestor: boolean; gestores: { id: number; nome: string; sou_eu: boolean }[]; hoje: string } | null;
  /** Dono ou SUPERADMIN: retranscrever, reiniciar, encerrar a gravação aberta. */
  pode_reprocessar: boolean;
  /** Gravação aberta ou com erro, sem texto ainda. */
  pode_descartar: boolean;
  tem_texto_bruto: boolean;
  tem_texto: boolean;
  tem_audio: boolean;
  partes_recebidas: number;
  ultima_parte_em: string | null;
  finalizada_automaticamente: boolean;
  papeis: { nome: string; papel: string }[];
  eventos_sugeridos: { indice: number; titulo: string; descricao: string | null }[];
  /** Só o dono agenda o evento sugerido (vai para a agenda dele). */
  pode_agendar: boolean;
  evento_na_agenda: number | null;
  url_web: string;
};

export type PaginaTranscricoes = { resultados: TranscricaoResumo[]; pagina: number; total: number; tem_mais: boolean; url_web: string };

export type ImportarImpulso = { titulo: string; descricao: string; prazo: string; gestor: number; precisa_aprovacao: boolean };

/** Papel de quem está na reunião (ajuda a IA a separar as falas). */
export type PapelParticipante = { name: string; role: string };

export type OpcoesGravacao = { papeis: string[]; tamanho_da_parte: number; evento: { id: number; titulo: string } | null };

export type CamposGravacao = {
  upload_id: string;
  titulo: string;
  papeis: PapelParticipante[];
  evento?: number | null;
  /** 'gravador' (gravado no app) ou 'arquivo' (áudio escolhido do celular). */
  origem: 'gravador' | 'arquivo';
};

export type PendenteServidor = {
  id: number;
  titulo: string;
  status: StatusTranscricao;
  origem: string;
  evento_id: number | null;
  partes_recebidas: number;
  ultima_parte_em: string | null;
  criada_em: string;
  etapa_rotulo: string | null;
  tentativas: number;
  finalizada_automaticamente: boolean;
  progresso_pct: number;
};

export type Andamento = {
  id: number;
  status: StatusTranscricao;
  erro: string | null;
  /** Processamento sem sinal de vida: o portal retoma sozinho, mas dá para reiniciar. */
  parado: boolean;
  segundos_sem_sinal: number;
  etapa_rotulo: string | null;
  tentativas: number;
  aguardando_nova_tentativa: boolean;
  partes_recebidas: number;
  ultima_parte_em: string | null;
  finalizada_automaticamente: boolean;
  progresso_pct: number;
};

export type TextoTranscricao = { formatada: string; bruto: string; cortado: boolean };

export const agenda = {
  async semana(inicio: string, fim: string, usuario?: number) {
    const { data } = await api.get<Semana>(`${BASE}/eventos/`, { params: { inicio, fim, usuario } });
    return data;
  },
  async disponibilidade(usuario: number, dia: string) {
    const { data } = await api.get<Disponibilidade>(`${BASE}/pessoas/${usuario}/disponibilidade/`, { params: { data: dia } });
    return data;
  },
  async solicitar(usuario: number, campos: CamposSolicitacao) {
    const { data } = await api.post<{ ok: boolean; mensagem: string; solicitacao: SolicitacaoCompleta }>(`${BASE}/pessoas/${usuario}/solicitar/`, campos);
    return data;
  },
  async solicitacoes(aba: 'recebidas' | 'enviadas') {
    const { data } = await api.get<{ aba: string; pendentes_recebidas: number; resultados: SolicitacaoCompleta[]; url_web: string }>(`${BASE}/solicitacoes/`, { params: { aba } });
    return data;
  },
  async cancelarSolicitacao(id: number) {
    const { data } = await api.post<{ ok: boolean; mensagem: string; solicitacao: SolicitacaoCompleta }>(`${BASE}/solicitacoes/${id}/cancelar/`);
    return data;
  },
  async linkAberto(id: number, acao: 'ligar' | 'desligar' | 'novo') {
    const { data } = await api.post<{ mensagem: string; transcricao: DetalheTranscricao }>(`${BASE}/transcricoes/${id}/link/`, { acao });
    return data;
  },
  async compartilhar(id: number, usuarios: number[]) {
    const { data } = await api.post<{ mensagem: string; transcricao: DetalheTranscricao }>(`${BASE}/transcricoes/${id}/compartilhar/`, { user_ids: usuarios });
    return data;
  },
  async evento(id: number) {
    const { data } = await api.get<DetalheEvento>(`${BASE}/eventos/${id}/`);
    return data;
  },
  async criar(campos: CamposEvento) {
    const { data } = await api.post<{ evento: DetalheEvento; sala: string | null; mensagem: string }>(`${BASE}/eventos/novo/`, campos);
    return data;
  },
  async editar(id: number, campos: CamposEvento) {
    const { data } = await api.post<{ evento: DetalheEvento; sala: string | null; mensagem: string }>(`${BASE}/eventos/${id}/editar/`, campos);
    return data;
  },
  async excluir(id: number, serie: boolean) {
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/eventos/${id}/excluir/`, { serie });
    return data;
  },
  async conflitos(inicio: string, fim: string, ignorar?: number) {
    const { data } = await api.get<{ conflitos: Evento[] }>(`${BASE}/eventos/conflitos/`, { params: { inicio, fim, ignorar } });
    return data.conflitos;
  },
  async opcoes() {
    const { data } = await api.get<Opcoes>(`${BASE}/opcoes/`);
    return data;
  },
  async convites() {
    const { data } = await api.get<{ convites: ConviteEvento[]; solicitacoes: SolicitacaoReuniao[] }>(`${BASE}/convites/`);
    return data;
  },
  async responderConvite(id: number, resposta: Resposta, observacao?: string) {
    const { data } = await api.post<{ ok: boolean; mensagem: string; status: StatusConvite; evento_id: number }>(`${BASE}/convites/${id}/responder/`, {
      resposta,
      observacao,
    });
    return data;
  },
  async responderSolicitacao(id: number, resposta: Resposta, observacao?: string) {
    const { data } = await api.post<{ ok: boolean; mensagem: string; status: string; evento_id: number | null }>(`${BASE}/solicitacoes/${id}/responder/`, {
      resposta,
      observacao,
    });
    return data;
  },
  async transcricoes(pagina: number) {
    const { data } = await api.get<PaginaTranscricoes>(`${BASE}/transcricoes/`, { params: { pagina } });
    return data;
  },
  async transcricao(id: number) {
    const { data } = await api.get<DetalheTranscricao>(`${BASE}/transcricoes/${id}/`);
    return data;
  },
  async atribuir(id: number, tarefa: number, usuario: number) {
    const { data } = await api.post<{ mensagem: string; transcricao: DetalheTranscricao }>(`${BASE}/transcricoes/${id}/tarefas/${tarefa}/responsavel/`, {
      user_id: usuario,
    });
    return data;
  },
  async opcoesGravacao(evento?: number | null) {
    const { data } = await api.get<OpcoesGravacao>(`${BASE}/transcricoes/gravacao/opcoes/`, { params: evento ? { evento } : {} });
    return data;
  },
  /** Um pedaço do áudio (arquivo temporário no celular). Pedaço repetido substitui o anterior no portal. */
  async enviarParte(campos: CamposGravacao, indice: number, total: number, arquivo: { uri: string; nome: string; tipo: string }) {
    const corpo = new FormData();
    corpo.append('upload_id', campos.upload_id);
    corpo.append('chunk_index', String(indice));
    corpo.append('total_chunks', String(total));
    corpo.append('origem', campos.origem);
    corpo.append('titulo', campos.titulo);
    corpo.append('papeis', JSON.stringify(campos.papeis));
    if (campos.evento) corpo.append('evento', String(campos.evento));
    // React Native aceita {uri, name, type} no FormData.
    corpo.append('audio', { uri: arquivo.uri, name: arquivo.nome, type: arquivo.tipo } as unknown as Blob);
    const { data } = await api.post<{ recebido: boolean; indice: number; transcricao_id: number }>(`${BASE}/transcricoes/gravacao/parte/`, corpo, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    });
    return data;
  },
  async finalizarGravacao(campos: CamposGravacao, total: number, duracaoSegundos: number) {
    const { data } = await api.post<{ id: number; status: StatusTranscricao; mensagem: string; partes_faltando: number; partes_recebidas: number }>(
      `${BASE}/transcricoes/gravacao/finalizar/`,
      { upload_id: campos.upload_id, total_chunks: total, titulo: campos.titulo, papeis: campos.papeis, evento: campos.evento ?? null, duracao_segundos: duracaoSegundos },
      { timeout: 60000 },
    );
    return data;
  },
  async pendentesServidor() {
    const { data } = await api.get<{ pendentes: PendenteServidor[] }>(`${BASE}/transcricoes/gravacao/pendentes/`);
    return data.pendentes;
  },
  async andamento(id: number) {
    const { data } = await api.get<Andamento>(`${BASE}/transcricoes/${id}/andamento/`);
    return data;
  },
  async reprocessar(id: number, textoBruto?: string) {
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/transcricoes/${id}/reprocessar/`, textoBruto ? { texto_bruto: textoBruto } : {});
    return data;
  },
  async descartar(id: number) {
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/transcricoes/${id}/descartar/`);
    return data;
  },
  /** ``inicio`` = data e hora local (AAAA-MM-DDTHH:MM), como o campo da web. */
  async agendarSugerido(id: number, indice: number, inicio: string, duracaoMinutos: number) {
    const { data } = await api.post<{ ok: boolean; evento_id: number; mensagem: string }>(`${BASE}/transcricoes/${id}/agendar/`, {
      indice,
      inicio,
      duracao_minutos: duracaoMinutos,
    });
    return data;
  },
  async texto(id: number) {
    const { data } = await api.get<TextoTranscricao>(`${BASE}/transcricoes/${id}/texto/`, { timeout: 45000 });
    return data;
  },
  async audio(id: number) {
    const { data } = await api.get<{ url: string; nome: string }>(`${BASE}/transcricoes/${id}/audio/`);
    return data;
  },
  async importarImpulso(id: number, tarefa: number, campos: ImportarImpulso) {
    const { data } = await api.post<{ mensagem: string; meta_id: number; aprovada: boolean; transcricao: DetalheTranscricao }>(
      `${BASE}/transcricoes/${id}/tarefas/${tarefa}/impulso/`,
      campos,
    );
    return data;
  },
};
