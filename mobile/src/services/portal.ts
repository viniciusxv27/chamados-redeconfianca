/** Chamadas à API, agrupadas por assunto. As telas usam via hooks (src/hooks/consultas.ts). */
import * as Application from 'expo-application';
import * as Device from 'expo-device';
import { Platform } from 'react-native';

import { api } from './api';
import type {
  Bloqueio,
  CartaoImpulsoHome,
  Categoria,
  Chamado,
  ChamadoResumo,
  Comentario,
  ComentarioComunicado,
  ComentarioSocial,
  Comunicado,
  ComunicadoResumo,
  DestinosReconhecimento,
  EdicaoComunicado,
  Elogio,
  OpcoesChamados,
  OpcoesComunicado,
  PerfilConta,
  PessoaBusca,
  PreferenciasNotificacao,
  RespostaAcaoChamado,
  Inicio,
  Modulo,
  Notificacao,
  FiltroMural,
  Opcao,
  Pagina,
  PaginaDestinatarios,
  PaginaReconhecimentos,
  PaginaSocial,
  PostSocial,
  Prioridade,
  SituacaoComunicado,
  Usuario,
} from './tipos';

export const sessao = {
  async entrar(email: string, senha: string) {
    const { data } = await api.post<{ token: string; usuario: Usuario; bloqueio: Bloqueio | null }>('/auth/login/', {
      email,
      senha,
      plataforma: Platform.OS,
      dispositivo: [Device.manufacturer, Device.modelName].filter(Boolean).join(' ') || Platform.OS,
      versao_app: Application.nativeApplicationVersion ?? '',
    });
    return data;
  },
  async sair() {
    await api.post('/auth/logout/');
  },
  async eu(atualizar = false) {
    const { data } = await api.get<{ usuario: Usuario; bloqueio: Bloqueio | null; notificacoes_nao_lidas: number }>(
      '/eu/',
      { params: atualizar ? { atualizar: 1 } : undefined },
    );
    return data;
  },
};

export async function buscarInicio() {
  const { data } = await api.get<Inicio>('/inicio/');
  return data;
}

export type FiltroChamados = {
  situacao: 'abertos' | 'concluidos' | 'todos';
  escopo: 'todos' | 'meus' | 'comigo' | 'setor';
  busca?: string;
  /** Os filtros da lista da web (setor, prioridade, etiquetas, datas; avançados para SUPERVISOR+). */
  setor?: number;
  categoria?: number;
  prioridade?: Prioridade;
  tags?: string;
  de?: string;
  ate?: string;
  responsavel?: string;
  atrasados?: '1';
  /** Status exatos, separados por vírgula (o filtro dos cartões do topo, com situacao=todos). */
  status?: string;
};

/** Um número do topo da lista (Total, Pendentes, Abertos…): toca e filtra, como em /tickets/. */
export type CartaoContagemChamados = {
  rotulo: string;
  n: number;
  ajuda: string;
  icone: string;
  filtro: { situacao?: FiltroChamados['situacao']; status?: string; prioridade?: string; atrasados?: '1' };
  ativo: boolean;
};

/** Arquivo escolhido no aparelho, como o FormData do React Native aceita. */
export type ArquivoLocal = { uri: string; nome: string; tipo: string };

function anexar(corpo: FormData, campo: string, a: ArquivoLocal) {
  corpo.append(campo, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
}

export const chamados = {
  async listar(filtro: FiltroChamados, pagina: number) {
    const { data } = await api.get<Pagina<ChamadoResumo>>('/chamados/', { params: { ...filtro, pagina } });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<Chamado>(`/chamados/${id}/`);
    return data;
  },
  async comentar(id: number, texto: string, tipo: 'COMMENT' | 'FOLLOW_UP' = 'COMMENT') {
    const { data } = await api.post<Comentario>(`/chamados/${id}/comentarios/`, { texto, tipo });
    return data;
  },
  /** Filtros, etiquetas, motivos de encerramento… (/n/chamados/opcoes/). */
  async opcoes() {
    const { data } = await api.get<OpcoesChamados>('/n/chamados/opcoes/');
    return data;
  },
  async pessoas(busca: string) {
    const { data } = await api.get<PessoaBusca[]>('/n/chamados/pessoas/', { params: { busca } });
    return data;
  },
  /** Ações do detalhe (cada uma passa pela view da web): assumir, status, prioridade, atribuir, etiquetas, editar. */
  async acao(id: number, acao: 'assumir' | 'status' | 'prioridade' | 'atribuir' | 'etiquetas' | 'editar', corpo: Record<string, unknown> = {}) {
    const { data } = await api.post<RespostaAcaoChamado>(`/n/chamados/${id}/${acao}/`, corpo);
    return data;
  },
  async anexar(id: number, arquivos: ArquivoLocal[]) {
    const corpo = new FormData();
    for (const a of arquivos) anexar(corpo, 'anexos', a);
    const { data } = await api.post<RespostaAcaoChamado>(`/n/chamados/${id}/anexos/`, corpo, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 5 * 60_000,
    });
    return data;
  },
  async apagarAnexo(id: number, anexo: number) {
    const { data } = await api.post<RespostaAcaoChamado>(`/n/chamados/${id}/anexos/${anexo}/apagar/`);
    return data;
  },
  async excluirComentario(comentario: number, motivo: string) {
    const { data } = await api.post<RespostaAcaoChamado>(`/n/chamados/comentario/${comentario}/excluir/`, { motivo });
    return data;
  },
  async excluir(id: number) {
    const { data } = await api.post<{ ok: true; mensagem: string }>(`/n/chamados/${id}/excluir/`);
    return data;
  },
  async setores() {
    const { data } = await api.get<Opcao[]>('/chamados/setores/');
    return data;
  },
  async categorias(setor: number) {
    const { data } = await api.get<Categoria[]>('/chamados/categorias/', { params: { setor } });
    return data;
  },
  async abrir(campos: {
    titulo: string;
    descricao: string;
    setor: number;
    categoria: number;
    prioridade: Prioridade;
    local?: string;
    /** "Para uma pessoa": dispensa a categoria. */
    paraPessoa?: number | null;
    copia?: number | null;
    responsavelLocal?: string;
    telefone?: string;
    anexos: { uri: string; nome: string; tipo: string }[];
    /** Formulário padronizado da categoria: {chave: valor} e os arquivos dos campos do tipo arquivo. */
    formulario?: { valores: Record<string, string>; arquivos: Record<string, { uri: string; nome: string; tipo: string } | undefined> } | null;
  }) {
    const corpo = new FormData();
    corpo.append('titulo', campos.titulo);
    corpo.append('descricao', campos.descricao);
    corpo.append('setor', String(campos.setor));
    if (campos.categoria) corpo.append('categoria', String(campos.categoria));
    corpo.append('prioridade', campos.prioridade);
    if (campos.local) corpo.append('local', campos.local);
    if (campos.paraPessoa) corpo.append('para_pessoa', String(campos.paraPessoa));
    if (campos.copia) corpo.append('copia', String(campos.copia));
    if (campos.responsavelLocal) corpo.append('responsavel_local', campos.responsavelLocal);
    if (campos.telefone) corpo.append('telefone', campos.telefone);
    if (campos.formulario) {
      corpo.append('campos', JSON.stringify(campos.formulario.valores));
      for (const [chave, a] of Object.entries(campos.formulario.arquivos)) {
        if (a) corpo.append(`campo_${chave}`, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
      }
    }
    for (const a of campos.anexos) {
      // React Native aceita {uri, name, type} no FormData.
      corpo.append('anexos', { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
    }
    const { data } = await api.post<ChamadoResumo>('/chamados/', corpo, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    });
    return data;
  },
};

export const comunicados = {
  async listar(pagina: number, soFeed = false) {
    const { data } = await api.get<Pagina<ComunicadoResumo>>('/comunicados/', { params: { pagina, ...(soFeed ? { fixados: 'nao' } : {}) } });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<Comunicado>(`/comunicados/${id}/`);
    return data;
  },
  async situacao(id: number, situacao: Exclude<SituacaoComunicado, 'NAO_VISUALIZADO'>) {
    const { data } = await api.post<{ situacao: SituacaoComunicado }>(`/comunicados/${id}/situacao/`, { situacao });
    return data;
  },
  async curtir(id: number) {
    const { data } = await api.post<{ curti: boolean; curtidas: number }>(`/comunicados/${id}/curtir/`);
    return data;
  },
  async opcoes() {
    const { data } = await api.get<OpcoesComunicado>('/n/comunicados/opcoes/');
    return data;
  },
  /** Novo comunicado (create_communication_view): para todos, pessoas ou grupos, com anexos. */
  async criar(campos: {
    titulo: string;
    texto: string;
    paraTodos: boolean;
    pessoas: number[];
    grupos: number[];
    fixado: boolean;
    popup: boolean;
    obrigatorio: boolean;
    corTitulo?: string;
    anexos: ArquivoLocal[];
  }) {
    const corpo = new FormData();
    corpo.append('titulo', campos.titulo);
    corpo.append('texto', campos.texto);
    corpo.append('para_todos', campos.paraTodos ? '1' : '0');
    corpo.append('pessoas', campos.pessoas.join(','));
    corpo.append('grupos', campos.grupos.join(','));
    corpo.append('fixado', campos.fixado ? '1' : '0');
    corpo.append('popup', campos.popup ? '1' : '0');
    corpo.append('obrigatorio', campos.obrigatorio ? '1' : '0');
    if (campos.corTitulo) corpo.append('cor_titulo', campos.corTitulo);
    for (const a of campos.anexos) anexar(corpo, 'anexos', a);
    const { data } = await api.post<{ ok: true; mensagem: string; id: number }>('/n/comunicados/criar/', corpo, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 10 * 60_000,
    });
    return data;
  },
  async edicao(id: number) {
    const { data } = await api.get<EdicaoComunicado>(`/n/comunicados/${id}/editar/`);
    return data;
  },
  /** Com `anexos` (novos) ou `remover_anexo` vai em multipart, como a edição da web. */
  async editar(id: number, corpo: Record<string, unknown>, anexos: ArquivoLocal[] = [], remover: number[] = []) {
    if (!anexos.length && !remover.length) {
      const { data } = await api.post<{ ok: true; mensagem: string }>(`/n/comunicados/${id}/editar/`, corpo);
      return data;
    }
    const form = new FormData();
    for (const [chave, valor] of Object.entries(corpo)) {
      if (valor === undefined || valor === null) continue;
      if (Array.isArray(valor)) form.append(chave, valor.join(','));
      else if (typeof valor === 'boolean') form.append(chave, valor ? '1' : '0');
      else form.append(chave, String(valor));
    }
    for (const r of remover) form.append('remover_anexo', String(r));
    for (const a of anexos) anexar(form, 'anexos', a);
    const { data } = await api.post<{ ok: true; mensagem: string }>(`/n/comunicados/${id}/editar/`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 10 * 60_000,
    });
    return data;
  },
  async excluir(id: number) {
    const { data } = await api.post<{ ok: true; mensagem: string }>(`/n/comunicados/${id}/excluir/`);
    return data;
  },
  async comentarios(id: number) {
    const { data } = await api.get<{ resultados: ComentarioComunicado[] }>(`/n/comunicados/${id}/comentarios/`);
    return data.resultados;
  },
  async comentar(id: number, texto: string) {
    const { data } = await api.post<{ resultados: ComentarioComunicado[] }>(`/n/comunicados/${id}/comentarios/`, { texto });
    return data.resultados;
  },
  async apagarComentario(comentario: number) {
    await api.post(`/n/comunicados/comentario/${comentario}/apagar/`);
  },
  /** Status de cada destinatário (só SUPERADMIN e quem enviou). */
  async destinatarios(id: number, filtro: { situacao: string; busca: string }, pagina: number) {
    const { data } = await api.get<PaginaDestinatarios>(`/comunicados/${id}/destinatarios/`, {
      params: { pagina, situacao: filtro.situacao || undefined, busca: filtro.busca || undefined },
    });
    return data;
  },
};

/** Mural de Reconhecimento (/compliments/mural/ do portal). */
export const reconhecimentos = {
  async listar(filtro: { ver: FiltroMural; busca: string }, pagina: number) {
    const { data } = await api.get<PaginaReconhecimentos>('/reconhecimentos/', {
      params: { pagina, ver: filtro.ver || undefined, q: filtro.busca || undefined },
    });
    return data;
  },
  async destinos(busca: string) {
    const { data } = await api.get<DestinosReconhecimento>('/n/reconhecimentos/destinos/', { params: { busca } });
    return data;
  },
  /** Dar reconhecimento (compliments.views.create_compliment). */
  async dar(campos: { tipo: 'pessoa' | 'setor'; alvo: number; estrelas: number; comentario: string }) {
    const { data } = await api.post<{ ok: true; mensagem: string; reconhecimento: Elogio }>('/n/reconhecimentos/criar/', campos);
    return data;
  },
};

/** Perfil e conta (/n/perfil/…). */
export const conta = {
  async ver() {
    const { data } = await api.get<PerfilConta>('/n/perfil/');
    return data;
  },
  async salvar(campos: Partial<PerfilConta['editaveis']>) {
    const { data } = await api.post<PerfilConta>('/n/perfil/', campos);
    return data;
  },
  async foto(arquivo: ArquivoLocal) {
    const corpo = new FormData();
    anexar(corpo, 'foto', arquivo);
    const { data } = await api.post<{ ok: true; foto: string }>('/n/perfil/foto/', corpo, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    });
    return data;
  },
  async senha(atual: string, nova: string, confirmacao: string) {
    const { data } = await api.post<{ ok: true; mensagem: string }>('/n/perfil/senha/', { atual, nova, confirmacao });
    return data;
  },
  async tema(tema: 'light' | 'dark') {
    const { data } = await api.post<{ ok: true; tema: 'light' | 'dark' }>('/n/perfil/tema/', { tema });
    return data;
  },
  async notificacoes(campos: Record<string, boolean | string>) {
    const { data } = await api.post<{ ok: true; mensagem: string; notificacoes: PreferenciasNotificacao }>('/n/perfil/notificacoes/', campos);
    return data;
  },
  async popupExperiencia(ligado: boolean) {
    const { data } = await api.post<{ ok: true; ligado: boolean }>('/n/perfil/popup-experiencia/', { ligado });
    return data;
  },
};

export const notificacoes = {
  async listar() {
    const { data } = await api.get<{ resultados: Notificacao[]; nao_lidas: number }>('/notificacoes/');
    return data;
  },
  async marcarLida(id: string) {
    const { data } = await api.post<{ nao_lidas: number }>(`/notificacoes/${id}/lida/`);
    return data;
  },
  async marcarTodas() {
    await api.post('/notificacoes/lidas/');
  },
};

export async function listarModulos() {
  const { data } = await api.get<Modulo[]>('/modulos/');
  return data;
}

/** Cartão do Impulso da home: null quando a pessoa não é do Impulso ou a conta falhou (204/403). */
export async function buscarImpulsoHome() {
  try {
    const r = await api.get<CartaoImpulsoHome | ''>('/m/impulso/home/');
    return r.status === 200 && r.data ? r.data : null;
  } catch {
    return null;
  }
}

/** Feed da rede (/social/ do portal): fotos e vídeos com curtidas e comentários. */
export const social = {
  async listar(antes?: number | null, limite?: number) {
    const { data } = await api.get<PaginaSocial>('/social/', { params: { antes: antes ?? undefined, limite } });
    return data;
  },
  async post(id: number) {
    const { data } = await api.get<PostSocial>(`/social/${id}/`);
    return data;
  },
  async publicar(campos: { uri: string; nome: string; tipo: string; legenda: string; largura?: number; altura?: number }) {
    const corpo = new FormData();
    corpo.append('midia', { uri: campos.uri, name: campos.nome, type: campos.tipo } as unknown as Blob);
    if (campos.legenda) corpo.append('legenda', campos.legenda);
    if (campos.largura) corpo.append('largura', String(Math.round(campos.largura)));
    if (campos.altura) corpo.append('altura', String(Math.round(campos.altura)));
    const { data } = await api.post<PostSocial>('/social/publicar/', corpo, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 10 * 60_000, // vídeo de até 100 MB no 4G
    });
    return data;
  },
  async curtir(id: number) {
    const { data } = await api.post<{ curti: boolean; curtidas: number }>(`/social/${id}/curtir/`);
    return data;
  },
  async comentar(id: number, texto: string) {
    const { data } = await api.post<{ comentario: ComentarioSocial; total_comentarios: number }>(`/social/${id}/comentar/`, { texto });
    return data;
  },
  async apagar(id: number) {
    await api.post(`/social/${id}/apagar/`);
  },
  async apagarComentario(id: number) {
    const { data } = await api.post<{ total_comentarios: number }>(`/social/comentario/${id}/apagar/`);
    return data;
  },
};

/** Busca global do portal (a do menu superior): chamados, comunicados, Facilitador, pessoas. */
export async function buscarNoPortal(q: string) {
  const { data } = await api.get<{ grupos: import('./tipos').GrupoBusca[] }>('/n/busca/', { params: { q } });
  return data.grupos;
}
