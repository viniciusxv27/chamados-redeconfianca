/** Módulo Usuários: a lista de colaboradores do portal (/users/manage/users/), só leitura. */
import { api } from '../api';
import type { Pagina } from '../tipos';

export type Hierarquia = 'PADRAO' | 'ADMINISTRATIVO' | 'SUPERVISOR' | 'ADMIN' | 'SUPERADMIN';
export type SituacaoUsuario = 'ATIVO' | 'INATIVO' | 'AFASTADO' | 'FERIAS';

export type UsuarioResumo = {
  id: number;
  nome: string;
  login: string;
  email: string;
  telefone: string | null;
  foto: string | null;
  cargo: string | null;
  setor: string | null;
  hierarquia: Hierarquia;
  hierarquia_nome: string;
  status: SituacaoUsuario;
  status_nome: string;
  /** false = não entra no portal (is_active desligado). */
  acesso_ativo: boolean;
  /** Só vem para quem a tela web mostra a coluna Saldo C$. */
  saldo_cs?: string;
};

export type UsuarioDetalhe = UsuarioResumo & {
  primeiro_nome: string;
  setor_principal: string | null;
  setores: string[];
  grupos: string[];
  admissao: string | null;
  /** 55 + DDD + número, pronto para wa.me (null se o telefone não parece do Brasil). */
  whatsapp: string | null;
  afastamento_retorno: string | null;
  ferias_inicio: string | null;
  ferias_fim: string | null;
  superadmin: boolean;
  /** Empresa (razão social) do vínculo do colaborador (09/12/2026). */
  empresa_contratacao?: string | null;
  url_web: string;
  /** Guia do exame admissional no portal (pré-cadastro aprovado e quem pode emitir). */
  url_guia?: string | null;
};

/** A ficha do nome clicável (/users/colaborador/<id>/): `equipe` e `gestao` só vêm conforme o nível de quem vê. */
export type FichaColaborador = {
  id: number;
  nome: string;
  primeiro_nome: string;
  foto: string | null;
  nivel: 'basico' | 'equipe' | 'gestao';
  sou_eu: boolean;
  inativo: boolean;
  desligado_em: string | null;
  cargo: string | null;
  setores: string[];
  email: string | null;
  equipe: {
    telefone: string | null;
    whatsapp: string | null;
    admissao: string | null;
    tempo_de_casa: string | null;
    aniversario: string | null;
    contrato: string | null;
    empresa: string | null;
    situacao: SituacaoUsuario;
    situacao_nome: string;
    ferias_ate: string | null;
    volta_em: string | null;
    pdv: string | null;
  } | null;
  gestao: { hierarquia_nome: string; abre_cadastro: boolean; pode_editar: boolean } | null;
};

export type TipoCategoria = 'empresa' | 'cargo';
export type ItemCategoria = { chave: string; nome: string; usos: number; so_sugestao: boolean };
export type Categorias = { itens: ItemCategoria[]; pode_editar: boolean; rotulo: string };

export type FiltrosUsuarios = {
  busca?: string;
  status?: SituacaoUsuario | '';
  setor?: number | null;
  hierarquia?: Hierarquia | '';
};

export type OpcoesUsuarios = {
  setores: { id: number; nome: string }[];
  hierarquias: { valor: Hierarquia; rotulo: string }[];
  situacoes: { valor: SituacaoUsuario; rotulo: string }[];
  totais: { usuarios: number; ativos: number; superadmins: number; por_status?: Partial<Record<SituacaoUsuario, number>> };
};

export const usuarios = {
  async listar(filtro: FiltrosUsuarios, pagina: number) {
    const params: Record<string, string | number> = { pagina };
    if (filtro.busca) params.busca = filtro.busca;
    if (filtro.status) params.status = filtro.status;
    if (filtro.setor) params.setor = filtro.setor;
    if (filtro.hierarquia) params.hierarquia = filtro.hierarquia;
    const { data } = await api.get<Pagina<UsuarioResumo>>('/m/usuarios/', { params });
    return data;
  },
  async opcoes() {
    const { data } = await api.get<OpcoesUsuarios>('/m/usuarios/filtros/');
    return data;
  },
  async ficha(id: number) {
    const { data } = await api.get<FichaColaborador>(`/m/usuarios/colaborador/${id}/`);
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<UsuarioDetalhe>(`/m/usuarios/${id}/`);
    return data;
  },
};

// ── Gestão (editar, grupos, senha, foto, pré-cadastro, grupos de comunicação) ──
// api_mobile/modulos/usuarios_gestao.py: cada ação com a trava da tela web correspondente.

export type CapacidadesGestao = {
  editar: boolean;
  pre_cadastro: boolean;
  revisar_pre_cadastro: boolean;
  grupos: boolean;
  /** Renomear/excluir Empresa de contratação e Cargo (SUPERADMIN e ADMINISTRAÇÃO). */
  categorias?: boolean;
  foto_de_outros: boolean;
  no_portal: { rotulo: string; caminho: string }[];
};

export type EdicaoUsuario = {
  pode_editar: boolean;
  motivo: string | null;
  pode_trocar_senha: boolean;
  pode_trocar_foto: boolean;
  valores: {
    email: string;
    telefone: string;
    cargo: string;
    hierarquia: Hierarquia;
    setor: number | null;
    setores: number[];
    situacao: SituacaoUsuario;
    motivo_inativacao: string;
    motivo_afastamento: string;
    retorno_afastamento: string | null;
    ferias_inicio: string | null;
    ferias_fim: string | null;
    empresa_contratacao?: string;
  };
  opcoes: {
    hierarquias: { valor: Hierarquia; rotulo: string }[];
    setores: { id: number; nome: string }[];
    cargos: string[];
    empresas_contratacao?: string[];
    situacoes: { valor: SituacaoUsuario; rotulo: string }[];
  };
  grupos: { id: number; nome: string; pelo_cargo: boolean }[];
  grupos_para_adicionar: { id: number; nome: string }[];
  pre_cadastro: string;
  url_ficha_completa: string;
  url_perfil: string;
};

export type PreCadastroItem = {
  id: number;
  nome: string;
  email: string;
  setor: string | null;
  cargo: string | null;
  situacao: string;
  criado_em: string | null;
  concluido_em: string | null;
  motivo_reprovacao: string | null;
  url_perfil: string;
};

export type PreCadastros = {
  pendentes: PreCadastroItem[];
  para_analisar: PreCadastroItem[];
  reprovados: PreCadastroItem[];
  aprovados: number;
  pode_revisar: boolean;
  documentos_extras: { id: number; nome: string }[];
  opcoes: { hierarquias: { valor: Hierarquia; rotulo: string }[]; setores: { id: number; nome: string }[]; empresas_contratacao?: string[] };
};

export type LinkPreCadastro = { id: number; nome?: string; telefone?: string | null; link: string | null };

export type GrupoComunicacao = {
  id: number;
  nome: string;
  descricao: string;
  ativo: boolean;
  membros: number;
  pessoas?: { id: number; nome: string; primeiro_nome: string; foto: string | null; setor: string | null; pelo_cargo: string | null }[];
  cargos?: string[];
  url_web?: string;
};

type Ok = { ok: true; mensagem?: string | null };

export const gestaoUsuarios = {
  async capacidades() {
    const { data } = await api.get<CapacidadesGestao>('/m/usuarios/gestao/');
    return data;
  },
  async edicao(id: number) {
    const { data } = await api.get<EdicaoUsuario>(`/m/usuarios/${id}/edicao/`);
    return data;
  },
  async editar(id: number, corpo: Record<string, unknown>) {
    const { data } = await api.post<Ok & { alteracoes: number }>(`/m/usuarios/${id}/editar/`, corpo);
    return data;
  },
  async grupo(id: number, grupo: number, acao: 'adicionar' | 'remover') {
    const { data } = await api.post<Ok>(`/m/usuarios/${id}/grupos/`, { grupo, acao });
    return data;
  },
  async senha(id: number, nova: string, confirmacao: string) {
    const { data } = await api.post<Ok>(`/m/usuarios/${id}/senha/`, { nova, confirmacao });
    return data;
  },
  async foto(id: number, arquivo: { uri: string; nome: string; tipo: string }) {
    const corpo = new FormData();
    corpo.append('foto', { uri: arquivo.uri, name: arquivo.nome, type: arquivo.tipo } as unknown as Blob);
    const { data } = await api.post<Ok & { foto: string }>(`/m/usuarios/${id}/foto/`, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
    return data;
  },
  async preCadastros() {
    const { data } = await api.get<PreCadastros>('/m/usuarios/pre-cadastro/');
    return data;
  },
  async criarPreCadastro(corpo: Record<string, unknown>) {
    const { data } = await api.post<Ok & LinkPreCadastro>('/m/usuarios/pre-cadastro/', corpo);
    return data;
  },
  async linkPreCadastro(id: number) {
    const { data } = await api.get<LinkPreCadastro>(`/m/usuarios/${id}/pre-cadastro/link/`);
    return data;
  },
  async aprovar(id: number) {
    const { data } = await api.post<Ok>(`/m/usuarios/${id}/pre-cadastro/aprovar/`);
    return data;
  },
  async reprovar(id: number, motivo: string, documentos: number[]) {
    const { data } = await api.post<Ok>(`/m/usuarios/${id}/pre-cadastro/reprovar/`, { motivo, documentos });
    return data;
  },
  async categorias(tipo: TipoCategoria) {
    const { data } = await api.get<Categorias>(`/m/usuarios/categorias/${tipo}/`);
    return data;
  },
  async renomearCategoria(tipo: TipoCategoria, corpo: { chave: string; nome: string }) {
    const { data } = await api.post<{ mensagem: string }>(`/m/usuarios/categorias/${tipo}/renomear/`, corpo);
    return data;
  },
  async excluirCategoria(tipo: TipoCategoria, corpo: { chave: string; acao: 'mover' | 'limpar' | ''; destino: string }) {
    const { data } = await api.post<{ mensagem: string }>(`/m/usuarios/categorias/${tipo}/excluir/`, corpo);
    return data;
  },
  async grupos() {
    const { data } = await api.get<{ resultados: GrupoComunicacao[]; pessoas_em_grupos: number }>('/m/usuarios/grupos/');
    return data;
  },
  async criarGrupo(corpo: { nome: string; descricao: string; pessoas: number[] }) {
    const { data } = await api.post<Ok & { grupo: GrupoComunicacao | null }>('/m/usuarios/grupos/', corpo);
    return data;
  },
  async grupoDetalhe(id: number) {
    const { data } = await api.get<GrupoComunicacao>(`/m/usuarios/grupos/${id}/`);
    return data;
  },
  async editarGrupo(id: number, corpo: Record<string, unknown>) {
    const { data } = await api.post<GrupoComunicacao>(`/m/usuarios/grupos/${id}/`, corpo);
    return data;
  },
  async excluirGrupo(id: number) {
    const { data } = await api.post<Ok>(`/m/usuarios/grupos/${id}/excluir/`);
    return data;
  },
};
