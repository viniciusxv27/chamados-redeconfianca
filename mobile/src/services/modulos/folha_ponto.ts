/**
 * Módulo Folha de Ponto (/api/mobile/v1/m/folha_ponto/ ↔ /folha-ponto/ do portal): as minhas folhas,
 * o PDF (link assinado, aberto dentro do app), a assinatura digital e a gestão (lista de todos,
 * periodicidade, reenviar PDF, importar, excluir, relatório de assinaturas e acessos).
 */
import { api } from '../api';
import type { Pessoa } from '../tipos';

const BASE = '/m/folha_ponto';

export type FolhaResumo = {
  id: number;
  mes: number;
  ano: number;
  competencia: string;
  periodo: string | null;
  assinada: boolean;
  assinada_em: string | null;
  semanal: boolean;
  periodicidade: string | null;
  pode_assinar: boolean;
  pendente: boolean;
  total_trabalhadas: string | null;
  total_saldo: string | null;
  dias_faltosos: number;
  pessoa?: Pessoa;
  nome_na_folha?: string | null;
  cpf?: string | null;
};

export type FolhaDetalhe = FolhaResumo & {
  proprio: boolean;
  gestor: boolean;
  periodicidade_manual: 'mensal' | 'semanal' | null;
  identificacao: { nome: string | null; cpf: string | null; funcao: string | null; admissao: string | null; empregador: string | null };
  totais: { rotulo: string; valor: string }[];
  marcacoes: { dia: string; semana: string; registro: string }[];
  assinatura: { em: string | null; ip: string | null; hash: string | null; imagem: string | null } | null;
  pdf: string | null;
  pdf_assinado: string | null;
  importada_por: Pessoa | null;
  importada_em: string | null;
  caminho_web: string;
};

export type MinhasFolhas = { anos: number[]; ano: number | null; pendentes: number; gestor: boolean; acessos: boolean; folhas: FolhaResumo[] };

export type FiltrosAdmin = { q?: string; ano?: string; mes?: string; loja?: string; periodicidade?: '' | 'semanal' | 'mensal'; status?: '' | 'assinadas' | 'pendentes' };

export type ListaAdmin = {
  pagina: number;
  total: number;
  tem_mais: boolean;
  resultados: FolhaResumo[];
  contagem: { semanais: number; mensais: number; assinadas: number; pendentes: number };
  acessos: boolean;
  lojas: { id: number; nome: string }[];
  meses: { valor: number; rotulo: string }[];
  anos: number[];
  relatorio: string | null;
};

export type Importacao = { pessoas: { id: number; nome: string; detalhe: string | null }[]; meses: { valor: number; rotulo: string }[]; anos: number[]; ano_atual: number; mes_atual: number };

export type ArquivoPdf = { uri: string; nome: string; tipo: string };

export type ModoImportacao = 'individual' | 'lote' | 'completo';

export type ResultadoImportacao = {
  success?: boolean;
  status?: string;
  message?: string;
  folha_id?: number;
  results?: { file?: string; status: string; message: string }[];
  total?: number;
  success_count?: number;
  created_count?: number;
  updated_count?: number;
  unmatched?: { nome_pdf: string; cpf: string }[];
};

export type Acessos = {
  mensagem: string | null;
  liberados: { pessoa: Pessoa; por: Pessoa | null; em: string | null }[];
  disponiveis: { id: number; nome: string; detalhe: string | null }[];
};

function arquivo(a: ArquivoPdf) {
  // React Native aceita {uri, name, type} no FormData.
  return { uri: a.uri, name: a.nome, type: a.tipo || 'application/pdf' } as unknown as Blob;
}

const multipart = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 };

export const folhaPonto = {
  async minhas(ano?: number | null) {
    const { data } = await api.get<MinhasFolhas>(`${BASE}/`, { params: { ano: ano || undefined } });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<FolhaDetalhe>(`${BASE}/${id}/`);
    return data;
  },
  async assinar(id: number, png: string) {
    const { data } = await api.post<FolhaDetalhe>(`${BASE}/${id}/assinar/`, { signature: png });
    return data;
  },
  async admin(f: FiltrosAdmin, pagina: number) {
    const { data } = await api.get<ListaAdmin>(`${BASE}/admin/`, { params: { ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)), pagina }, timeout: 60000 });
    return data;
  },
  async periodicidade(id: number, acao: 'mensal' | 'semanal' | 'auto') {
    const { data } = await api.post<{ mensagem: string; folha: FolhaDetalhe }>(`${BASE}/${id}/periodicidade/`, { acao });
    return data;
  },
  async excluir(id: number) {
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/${id}/excluir/`, {});
    return data;
  },
  async reenviarPdf(id: number, pdf: ArquivoPdf) {
    const corpo = new FormData();
    corpo.append('pdf_file', arquivo(pdf));
    const { data } = await api.post<{ mensagem: string; folha: FolhaDetalhe }>(`${BASE}/${id}/reenviar-pdf/`, corpo, multipart);
    return data;
  },
  async importacao() {
    const { data } = await api.get<Importacao>(`${BASE}/admin/importacao/`);
    return data;
  },
  async importar(modo: ModoImportacao, campos: { mes: number; ano: number; usuario?: number | null; sobrescrever?: boolean; periodicidade?: string; arquivos: ArquivoPdf[] }) {
    const corpo = new FormData();
    corpo.append('month', String(campos.mes));
    corpo.append('year', String(campos.ano));
    if (campos.sobrescrever) corpo.append('overwrite', '1');
    if (modo === 'individual') {
      corpo.append('user_id', String(campos.usuario ?? ''));
      if (campos.arquivos[0]) corpo.append('pdf_file', arquivo(campos.arquivos[0]));
    } else if (modo === 'completo') {
      if (campos.arquivos[0]) corpo.append('pdf_file', arquivo(campos.arquivos[0]));
    } else {
      if (campos.periodicidade) corpo.append('periodicity', campos.periodicidade);
      for (const a of campos.arquivos) corpo.append('pdf_files', arquivo(a));
    }
    const { data } = await api.post<ResultadoImportacao>(`${BASE}/admin/importar/?modo=${modo}`, corpo, multipart);
    return data;
  },
  async excluirMes(mes: number, ano: number) {
    const { data } = await api.post<{ success: boolean; deleted: number; message: string }>(`${BASE}/admin/excluir-lote/`, { month: mes, year: ano });
    return data;
  },
  async acessos() {
    const { data } = await api.get<Acessos>(`${BASE}/admin/acessos/`);
    return data;
  },
  async mudarAcesso(acao: 'grant' | 'revoke', userId: number) {
    const { data } = await api.post<Acessos>(`${BASE}/admin/acessos/`, { acao, user_id: userId });
    return data;
  },
};
