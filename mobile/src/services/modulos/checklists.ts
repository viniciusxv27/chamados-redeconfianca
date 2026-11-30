/**
 * Módulo Checklists ADM (/api/mobile/v1/m/checklists/): meus checklists do dia,
 * preencher item a item, evidências e o acompanhamento do gestor (só leitura).
 * Enviar, subir e excluir evidência passam pelas próprias views do portal: as
 * mensagens de erro são as mesmas da web.
 */
import { api } from '../api';
import type { Pagina, Pessoa } from '../tipos';

const BASE = '/m/checklists';

export type StatusExecucao = 'pending' | 'in_progress' | 'completed' | 'overdue' | 'awaiting_approval';
export type TipoTarefa = 'normal' | 'yes_no' | 'dropdown';
export type Situacao = 'yes' | 'no' | 'not_applicable';

export type ExecucaoResumo = {
  id: number;
  checklist: string;
  setor: string | null;
  data: string;
  periodo: 'morning' | 'afternoon';
  periodo_nome: string;
  status: StatusExecucao;
  status_nome: string;
  total: number;
  feitas: number;
  progresso: number;
  atrasado: boolean;
  pode_preencher: boolean;
  enviado_em: string | null;
  responsavel?: Pessoa | null;
};

export type Evidencia = {
  id: number | null;
  tipo: 'image' | 'video' | 'document';
  nome: string;
  imagem: boolean;
  enviada_em: string | null;
  url: string;
  removivel: boolean;
};

export type Instrucao = { tipo: 'image' | 'video' | 'document'; titulo: string; url: string };

export type Tarefa = {
  id: number;
  tarefa_id: number;
  titulo: string;
  descricao: string;
  tipo: TipoTarefa;
  obrigatoria: boolean;
  pontos: number;
  feita: boolean;
  resposta: 'yes' | 'no' | null;
  situacao: Situacao | null;
  observacao: string;
  concluida_em: string | null;
  aprovacao: { status: 'pending' | 'approved' | 'rejected'; nome: string; observacao: string | null; em: string | null };
  evidencias: Evidencia[];
  instrucoes: Instrucao[];
};

export type Execucao = ExecucaoResumo & {
  descricao: string;
  atribuido_por: Pessoa | null;
  iniciado_em: string | null;
  concluido_em: string | null;
  observacoes: string;
  sou_executor: boolean;
  /** Mostra aprovar/reprovar (a conta da tela web + a das views de aprovar). */
  pode_aprovar: boolean;
  tarefas: Tarefa[];
  url_web: string;
};

export type InicioChecklists = {
  hoje: string;
  execucoes: ExecucaoResumo[];
  contadores: { hoje_abertos: number; hoje_enviados: number; atrasados: number; atrasados_dias: number; aguardando_aprovacao: number };
  gestor: boolean;
  url_web: string;
};

export type FiltroExecucoes = 'pendentes' | 'enviados' | 'todos';

/** O que o app guarda enquanto a pessoa preenche (vai tudo junto no "Enviar"). */
export type Resposta = { id: number; feita?: boolean; resposta?: 'yes' | 'no' | null; situacao?: Situacao | '' | null; observacao?: string };

export type Turno = { total: number; pendentes: number; andamento: number; feitos: number };

export type LinhaPessoa = { pessoa: Pessoa; manha: Turno; tarde: Turno; atrasados: number; total: number; feitos: number; taxa: number };

export type Loja = { loja: string; pessoas: LinhaPessoa[]; total: number; feitos: number; faltam: number; atrasados: number; taxa: number };

export type Acompanhamento = {
  data: string;
  limite_atraso: string;
  totais: { pessoas: number; total: number; feitos: number; faltam: number; atrasados: number; taxa: number };
  lojas: Loja[];
  url_web: string;
};

export type AcompanhamentoPessoa = { data: string; pessoa: Pessoa; do_dia: ExecucaoResumo[]; atrasados: ExecucaoResumo[] };

export type ArquivoLocal = { uri: string; nome: string; tipo: string };

// ── Gestão (api_mobile/modulos/checklists_gestao.py) ───────────────────────

export type Opcao<T extends string = string> = { valor: T; rotulo: string };
export type ItemId = { id: number; nome: string };
export type PessoaCurta = { id: number; nome: string; setor: string | null };

export type PoderesGestao = {
  atribuir: boolean;
  modelos: boolean;
  aprovar: boolean;
  relatorio: boolean;
  exportar: boolean;
  execucoes: boolean;
  agenda_do_dia: boolean;
  aprovadores: boolean;
  atribuicoes_pendentes: boolean;
  decidir_pendentes: boolean;
};

export type Gestao = { pode: PoderesGestao; contadores: { aguardando_aprovacao: number; atribuicoes_pendentes: number } };

export type ItemDia = {
  id: number;
  atribuicao_id: number;
  checklist: string;
  responsavel: string;
  responsavel_id: number;
  atribuido_por: string | null;
  status: StatusExecucao;
  status_nome: string;
  periodo: 'morning' | 'afternoon';
  periodo_nome: string;
  progresso: number;
  pode_desatribuir: boolean;
};

export type ModeloCurto = { id: number; nome: string; descricao: string; setor: string | null; setor_id: number | null; ativo: boolean; tarefas: number | null };

export type Agenda = 'this_week' | 'weekdays_month' | 'weekends_month' | 'daily' | 'custom';
export type PeriodoAtribuicao = 'morning' | 'afternoon' | 'both';

export type OpcoesAtribuir = {
  modelos: ModeloCurto[];
  grupos: { id: number; nome: string; membros: number }[];
  agendas: Opcao<Agenda>[];
  periodos: Opcao<PeriodoAtribuicao>[];
  precisa_aprovacao: boolean;
};

export type PedidoAtribuir = {
  modelos: number[];
  tipo: 'user' | 'group';
  pessoa?: number | null;
  grupo?: number | null;
  agenda: Agenda;
  periodo: PeriodoAtribuicao;
  inicio?: string;
  fim?: string;
  datas?: string[];
};

export type ListaModelos = Pagina<ModeloCurto & { criado_por: string | null; criado_em: string | null }> & {
  setores?: ItemId[];
  totais?: { total: number; ativos: number; inativos: number };
};

export type TarefaModelo = { id?: number; titulo: string; descricao: string; tipo: TipoTarefa; tipo_nome?: string; pontos: number; obrigatoria: boolean; materiais?: { tipo: string; titulo: string }[] };

export type Modelo = ModeloCurto & {
  tarefas: TarefaModelo[];
  uso: { atribuicoes_ativas: number; respostas_gravadas: number };
  pode_editar: boolean;
  setores: ItemId[];
  tipos: Opcao<TipoTarefa>[];
};

export type CamposModelo = { nome: string; descricao: string; setor: number | null; ativo: boolean; tarefas: TarefaModelo[]; confirmar?: boolean };

/** Material de instrução novo: a tarefa (índice no formulário) e o arquivo do aparelho. */
export type MaterialNovo = { tarefa: number; tipo: 'images' | 'videos' | 'documents'; arquivo: ArquivoLocal };

export type FiltrosExecucoes = { modelo?: number | null; setor?: number | null; pessoa?: number | null; de?: string; ate?: string; status?: string; periodo?: string };

export type ListaAprovacoes = Pagina<ExecucaoResumo> & {
  status: string;
  totais?: { aguardando: number; aprovados_hoje: number };
  setores?: ItemId[];
  modelos?: ItemId[];
  status_opcoes?: Opcao<StatusExecucao>[];
};

export type ListaExecucoesAdmin = Pagina<ExecucaoResumo> & {
  de: string;
  ate: string;
  totais?: Record<'total' | StatusExecucao, number>;
  setores?: ItemId[];
  modelos?: ItemId[];
  pessoas?: ItemId[];
  status_opcoes?: Opcao<StatusExecucao>[];
  periodo_opcoes?: Opcao[];
};

export type Pendente = {
  id: number;
  modelo: { id: number; nome: string; setor: string | null };
  para: PessoaCurta | null;
  por: PessoaCurta | null;
  agenda: Agenda;
  agenda_nome: string;
  periodo: PeriodoAtribuicao;
  periodo_nome: string;
  inicio: string | null;
  fim: string | null;
  datas: string[];
  status: 'pending' | 'approved' | 'rejected';
  status_nome: string;
  decidido_por: PessoaCurta | null;
  decidido_em: string | null;
  motivo: string | null;
  criado_em: string | null;
};

export type Aprovadores = {
  aprovadores: { id: number; pessoa: PessoaCurta; setor: string | null; setor_id: number | null; adicionado_por: string | null; adicionado_em: string | null }[];
  disponiveis: PessoaCurta[];
  setores: ItemId[];
};

export type LinhaRelatorio = { pessoa: Pessoa; total: number; feitos: number; pendentes: number; atrasados: number; aguardando: number; taxa: number };

export type Relatorio = {
  de: string;
  ate: string;
  status: string;
  totais: { total: number; feitos: number; pendentes: number; atrasados: number; taxa: number };
  pessoas: LinhaRelatorio[];
  setores: ItemId[];
  modelos: ItemId[];
};

export type Mensagem = { mensagem: string };
export type MensagemComExecucao = Mensagem & { execucao?: Execucao };

/** Tira o que está vazio (o axios mandaria "null"). */
function limpo<T extends object>(f: T) {
  return Object.fromEntries(Object.entries(f).filter(([, v]) => v !== null && v !== undefined && v !== '')) as Partial<T>;
}

export const checklists = {
  async inicio() {
    const { data } = await api.get<InicioChecklists>(`${BASE}/inicio/`);
    return data;
  },
  async execucoes(filtro: FiltroExecucoes, pagina: number) {
    const { data } = await api.get<Pagina<ExecucaoResumo> & { filtro: FiltroExecucoes }>(`${BASE}/execucoes/`, { params: { filtro, pagina } });
    return data;
  },
  async execucao(id: number) {
    const { data } = await api.get<Execucao>(`${BASE}/execucoes/${id}/`);
    return data;
  },
  async enviar(id: number, respostas: Resposta[]) {
    const { data } = await api.post<{ mensagem: string; execucao: Execucao }>(`${BASE}/execucoes/${id}/enviar/`, { respostas }, { timeout: 60000 });
    return data;
  },
  async subirEvidencias(tarefaId: number, arquivos: ArquivoLocal[]) {
    const corpo = new FormData();
    // React Native aceita {uri, name, type} no FormData.
    for (const a of arquivos) corpo.append('files', { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
    const { data } = await api.post<{ mensagem: string; tarefa: Tarefa }>(`${BASE}/tarefas/${tarefaId}/evidencias/`, corpo, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    });
    return data;
  },
  async excluirEvidencia(id: number) {
    const { data } = await api.post<{ mensagem: string; tarefa: Tarefa }>(`${BASE}/evidencias/${id}/excluir/`);
    return data;
  },
  async acompanhamento(dia: string) {
    const { data } = await api.get<Acompanhamento>(`${BASE}/acompanhamento/`, { params: { data: dia }, timeout: 45000 });
    return data;
  },
  async acompanhamentoPessoa(id: number, dia: string) {
    const { data } = await api.get<AcompanhamentoPessoa>(`${BASE}/acompanhamento/pessoas/${id}/`, { params: { data: dia } });
    return data;
  },

  // ── Gestão ──
  async gestao() {
    const { data } = await api.get<Gestao>(`${BASE}/gestao/`);
    return data;
  },
  async dia(dia: string) {
    const { data } = await api.get<{ data: string; itens: ItemDia[] }>(`${BASE}/dia/`, { params: { data: dia }, timeout: 45000 });
    return data;
  },
  async desatribuir(atribuicao: number) {
    const { data } = await api.post<Mensagem>(`${BASE}/atribuicoes/${atribuicao}/desatribuir/`);
    return data;
  },
  async opcoesAtribuir() {
    const { data } = await api.get<OpcoesAtribuir>(`${BASE}/atribuir/opcoes/`);
    return data;
  },
  async buscarPessoas(q: string) {
    const { data } = await api.get<{ pessoas: PessoaCurta[] }>(`${BASE}/atribuir/pessoas/`, { params: { q } });
    return data.pessoas;
  },
  async membrosDoGrupo(id: number) {
    const { data } = await api.get<{ grupo: string; total: number; membros: PessoaCurta[] }>(`${BASE}/atribuir/grupos/${id}/`);
    return data;
  },
  async atribuir(pedido: PedidoAtribuir) {
    const { data } = await api.post<Mensagem & { aguardando_aprovacao: boolean }>(`${BASE}/atribuir/`, pedido, { timeout: 90000 });
    return data;
  },
  async modelos(filtros: { setor?: number | null; situacao?: string; busca?: string }, pagina: number) {
    const { data } = await api.get<ListaModelos>(`${BASE}/modelos/`, { params: { ...limpo(filtros), pagina } });
    return data;
  },
  async modelo(id: number) {
    const { data } = await api.get<Modelo>(`${BASE}/modelos/${id}/`);
    return data;
  },
  async salvarModelo(id: number | null, campos: CamposModelo, materiais: MaterialNovo[] = []) {
    const url = id ? `${BASE}/modelos/${id}/editar/` : `${BASE}/modelos/novo/`;
    if (!materiais.length) {
      const { data } = await api.post<Mensagem>(url, campos, { timeout: 60000 });
      return data;
    }
    const corpo = new FormData();
    corpo.append('dados', JSON.stringify(campos));
    // React Native aceita {uri, name, type} no FormData; o nome do campo é o do formulário web.
    for (const m of materiais) corpo.append(`task_${m.tipo}_${m.tarefa}[]`, { uri: m.arquivo.uri, name: m.arquivo.nome, type: m.arquivo.tipo } as unknown as Blob);
    const { data } = await api.post<Mensagem>(url, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000 });
    return data;
  },
  async excluirModelo(id: number) {
    const { data } = await api.post<Mensagem>(`${BASE}/modelos/${id}/excluir/`);
    return data;
  },
  async aprovacoes(filtros: { status?: string; setor?: number | null; modelo?: number | null; pessoa?: number | null; data?: string }, pagina: number) {
    const { data } = await api.get<ListaAprovacoes>(`${BASE}/aprovacoes/`, { params: { ...limpo(filtros), status: filtros.status ?? 'awaiting_approval', pagina } });
    return data;
  },
  async aprovarExecucao(id: number) {
    const { data } = await api.post<MensagemComExecucao>(`${BASE}/execucoes/${id}/aprovar/`);
    return data;
  },
  async reprovarExecucao(id: number, motivo: string) {
    const { data } = await api.post<MensagemComExecucao>(`${BASE}/execucoes/${id}/reprovar/`, { motivo });
    return data;
  },
  async aprovarTodos() {
    const { data } = await api.post<Mensagem>(`${BASE}/aprovacoes/aprovar-todos/`, {}, { timeout: 90000 });
    return data;
  },
  async reprovarTodos(motivo: string) {
    const { data } = await api.post<Mensagem>(`${BASE}/aprovacoes/reprovar-todos/`, { motivo }, { timeout: 90000 });
    return data;
  },
  async decidirTarefa(id: number, acao: 'aprovar' | 'reprovar' | 'desfazer', motivo?: string) {
    const { data } = await api.post<MensagemComExecucao>(`${BASE}/tarefas/${id}/${acao}/`, acao === 'reprovar' ? { motivo: motivo ?? '' } : {});
    return data;
  },
  async pendentes() {
    const { data } = await api.get<{ pendentes: Pendente[]; historico: Pendente[]; pode_decidir: boolean }>(`${BASE}/atribuicoes-pendentes/`);
    return data;
  },
  async decidirPendente(id: number | 'todas', acao: 'aprovar' | 'reprovar', motivo?: string) {
    const url = id === 'todas' ? `${BASE}/atribuicoes-pendentes/${acao}-todas/` : `${BASE}/atribuicoes-pendentes/${id}/${acao}/`;
    const { data } = await api.post<Mensagem>(url, acao === 'reprovar' ? { motivo: motivo ?? '' } : {}, { timeout: 90000 });
    return data;
  },
  async aprovadores() {
    const { data } = await api.get<Aprovadores>(`${BASE}/aprovadores/`);
    return data;
  },
  async adicionarAprovador(pessoa: number, setor: number | null) {
    const { data } = await api.post<Mensagem>(`${BASE}/aprovadores/adicionar/`, { pessoa, setor });
    return data;
  },
  async removerAprovador(id: number) {
    const { data } = await api.post<Mensagem>(`${BASE}/aprovadores/${id}/remover/`);
    return data;
  },
  async execucoesAdmin(filtros: FiltrosExecucoes, pagina: number) {
    const { data } = await api.get<ListaExecucoesAdmin>(`${BASE}/admin/execucoes/`, { params: { ...limpo(filtros), pagina }, timeout: 45000 });
    return data;
  },
  async excluirExecucoes(ids: number[]) {
    const { data } = await api.post<Mensagem>(`${BASE}/admin/execucoes/excluir/`, { ids }, { timeout: 90000 });
    return data;
  },
  async excluirDuplicadas(filtros: FiltrosExecucoes) {
    const { data } = await api.post<Mensagem & { deleted_count?: number }>(`${BASE}/admin/execucoes/excluir-duplicadas/`, limpo(filtros), { timeout: 90000 });
    return data;
  },
  async excluirFiltradas(filtros: FiltrosExecucoes, total: number) {
    const { data } = await api.post<Mensagem & { deleted_count?: number }>(`${BASE}/admin/execucoes/excluir-filtradas/`, { ...limpo(filtros), total }, { timeout: 90000 });
    return data;
  },
  async relatorio(filtros: FiltrosExecucoes) {
    const { data } = await api.get<Relatorio>(`${BASE}/relatorio/`, { params: limpo(filtros), timeout: 45000 });
    return data;
  },
  /** O CSV da exportação do portal, como texto (o app grava e abre o compartilhar). */
  async exportar(filtros: FiltrosExecucoes) {
    const { data } = await api.get<string>(`${BASE}/exportar/`, { params: limpo(filtros), responseType: 'text', timeout: 120000 });
    return data;
  },
};
