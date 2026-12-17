/**
 * Módulo Contatos do ADM (/contatos/ da web): quem resolve o quê no administrativo. Todos veem; o SUPERADMIN e
 * os gestores que ele escolhe criam, editam, ordenam e excluem contatos e setores (as views da web gravam).
 * Ligar, WhatsApp e e-mail usam só o que o contato publica — nunca o telefone/e-mail do cadastro.
 */
import { api } from '../api';

const BASE = '/m/contatos';

export type SetorRef = { id: number; nome: string; cor: string };
export type PessoaChefia = { id: number; nome: string; foto: string | null };

export type Contato = {
  id: number;
  nome: string;
  iniciais: string;
  cargo: string;
  setor: number;
  setor_nome: string;
  cor: string;
  regiao: string;
  itens: string[];
  supervisor: boolean;
  responde: SetorRef[];
  foto: string | null;
  telefone: string | null;
  whatsapp: string | null;
  ligar: string | null;
  email: string | null;
  busca: string;
  /** Só para quem edita. */
  saiu?: boolean;
  user?: number | null;
  ligado?: string | null;
  responsabilidades?: string;
};

export type SetorContatos = {
  id: number;
  nome: string;
  cor: string;
  cor_chave: string;
  icone: string;
  icone_web: string;
  chefia: PessoaChefia[];
  contatos: Contato[];
};

export type OpcaoCor = { chave: string; nome: string; cor: string };
export type OpcaoIcone = { chave: string; icone: string };

export type ListaContatos = {
  editor: boolean;
  superadmin: boolean;
  total: number;
  supervisao: Contato[];
  setores: SetorContatos[];
  cores?: OpcaoCor[];
  icones?: OpcaoIcone[];
};

export type RespostaContatos = ListaContatos & { ok: true; mensagem: string; id?: number };

export type CamposContato = {
  pk: number | null;
  nome: string;
  cargo: string;
  setor: number | null;
  regiao: string;
  responsabilidades: string;
  telefone: string;
  email: string;
  user: number | null;
  supervisor: boolean;
  lidera: number[];
};

export type CamposSetor = { pk: number | null; nome: string; cor: string; icone: string };

export type PessoaCadastro = { id: number; nome: string; cargo: string; setor: string; foto: string | null };

export type GestorContatos = {
  id: number;
  user: number;
  nome: string;
  setor: string | null;
  foto: string | null;
  liberado_por: string | null;
  criado_em: string | null;
};

export const contatos = {
  async lista() {
    const { data } = await api.get<ListaContatos>(`${BASE}/`);
    return data;
  },
  async salvar(c: CamposContato) {
    const { data } = await api.post<RespostaContatos>(`${BASE}/salvar/`, c);
    return data;
  },
  async excluir(id: number) {
    const { data } = await api.post<RespostaContatos>(`${BASE}/${id}/excluir/`);
    return data;
  },
  /** ``setor`` null = tópico Supervisão (só a ordem muda). */
  async ordem(ids: number[], setor: number | null) {
    const { data } = await api.post<RespostaContatos>(`${BASE}/ordem/`, { ids, setor });
    return data;
  },
  async salvarSetor(s: CamposSetor) {
    const { data } = await api.post<RespostaContatos>(`${BASE}/setores/salvar/`, s);
    return data;
  },
  async excluirSetor(id: number) {
    const { data } = await api.post<RespostaContatos>(`${BASE}/setores/${id}/excluir/`);
    return data;
  },
  async ordemSetores(ids: number[]) {
    const { data } = await api.post<RespostaContatos>(`${BASE}/setores/ordem/`, { ids });
    return data;
  },
  async pessoas(q: string) {
    const { data } = await api.get<{ resultados: PessoaCadastro[] }>(`${BASE}/pessoas/`, { params: { q } });
    return data.resultados;
  },
  async gestores() {
    const { data } = await api.get<{ gestores: GestorContatos[] }>(`${BASE}/gestores/`);
    return data.gestores;
  },
  async incluirGestor(user: number) {
    const { data } = await api.post<{ ok: true; mensagem: string; gestores: GestorContatos[] }>(`${BASE}/gestores/`, { user });
    return data;
  },
  async removerGestor(id: number) {
    const { data } = await api.post<{ ok: true; mensagem: string; gestores: GestorContatos[] }>(`${BASE}/gestores/${id}/remover/`);
    return data;
  },
};
