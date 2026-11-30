/** Módulo Contracheque: meus holerites, informes de rendimentos e assinatura (/contracheque/ do portal). */
import { api } from '../api';
import type { Pagina } from '../tipos';

/** Valores em reais chegam como texto decimal ("2345.67"): use `reais()` de utils/dinheiro. */
export type HoleriteResumo = {
  id: number;
  mes: number;
  ano: number;
  competencia: string;
  mes_nome: string;
  liquido: string | null;
  proventos: string | null;
  descontos: string | null;
  assinado: boolean;
  assinado_em: string | null;
};

export type InformeResumo = {
  id: number;
  ano_base: number;
  exercicio: number;
  total_rendimentos: string | null;
  irrf: string | null;
};

export type PessoaResumo = { id: number; nome: string; primeiro_nome: string; foto: string | null; setor: string | null };

export type RegistroAssinatura = { em: string | null; ip: string | null; hash: string | null; imagem: string | null };

export type HoleriteDetalhe = HoleriteResumo & {
  /** Só vem quando quem abre é da administração vendo o holerite de outra pessoa. */
  de_outra_pessoa: PessoaResumo | null;
  funcionario: { nome: string | null; cpf: string | null; cargo: string | null; admissao: string | null; departamento: string | null };
  salario_base: string | null;
  itens_proventos: { descricao: string; valor: string }[];
  itens_descontos: { descricao: string; valor: string }[];
  bases: { rotulo: string; valor: string | null }[];
  pode_assinar: boolean;
  assinatura: RegistroAssinatura | null;
  tem_pdf: boolean;
  /** Links assinados (valem 5 min): peça o detalhe de novo se expirar. */
  pdf: string | null;
  pdf_assinado: string | null;
  caminho_web: string;
};

export type InformeDetalhe = InformeResumo & {
  de_outra_pessoa: PessoaResumo | null;
  beneficiario: { nome: string | null; cpf: string | null };
  total_isentos: string | null;
  secoes: { titulo: string; linhas: { rotulo: string; valor: string | null }[] }[];
  pdf: string | null;
  caminho_web: string;
};

export type InicioContracheque = {
  anos: number[];
  pendentes: number;
  contracheques: HoleriteResumo[];
  informes: InformeResumo[];
  administra: boolean;
};

export const contracheque = {
  async inicio() {
    const { data } = await api.get<InicioContracheque>('/m/contracheque/');
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<HoleriteDetalhe>(`/m/contracheque/${id}/`);
    return data;
  },
  async informe(id: number) {
    const { data } = await api.get<InformeDetalhe>(`/m/contracheque/informes/${id}/`);
    return data;
  },
  /** `assinatura` = data URL PNG (o mesmo formato do quadro da web). */
  async assinar(id: number, assinatura: string) {
    const { data } = await api.post<HoleriteDetalhe>(`/m/contracheque/${id}/assinar/`, { signature: assinatura });
    return data;
  },
};

// ── Administração (/m/contracheque/gestao/): SUPERADMIN e ADMINISTRAÇÃO ──────

const G = '/m/contracheque/gestao';
const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 };

export type Opcao = { valor: number; rotulo: string };

export type PainelAdmin = {
  anos: number[];
  anos_informe: number[];
  meses: Opcao[];
  ultimo: { ano: number; mes: number } | null;
  ano_atual: number;
  anos_importacao: number[];
  total_holerites: number;
  total_informes: number;
  caminho_web: string;
};

export type PessoaAdmin = { id: number; nome: string; setor: string | null };

export type HoleriteAdmin = {
  id: number;
  pessoa: PessoaAdmin;
  nome_no_pdf: string | null;
  cpf: string | null;
  mes: number;
  ano: number;
  competencia: string;
  liquido: string | null;
  assinado: boolean;
  assinado_em: string | null;
  tem_pdf: boolean;
  enviado_por: string | null;
  enviado_em: string | null;
};

export type InformeAdmin = {
  id: number;
  pessoa: PessoaAdmin;
  nome_no_pdf: string | null;
  cpf: string | null;
  ano_base: number;
  exercicio: number;
  total_rendimentos: string;
  irrf: string;
  tem_pdf: boolean;
  enviado_por: string | null;
  enviado_em: string | null;
};

export type ResultadoImportacao = {
  mensagem: string;
  importados: number;
  criados?: number | null;
  atualizados?: number | null;
  total?: number | null;
  leu_valores?: boolean | null;
  resultados: { arquivo: string | null; situacao: string; situacao_nome: string; mensagem: string }[];
  nao_encontrados: { nome: string; cpf: string | null }[];
  planilha_nao_encontrados: string | null;
};

export type Assinaturas = {
  mes: number | null;
  ano: number | null;
  vazio?: boolean;
  competencia?: string;
  total: number;
  assinados: number;
  nao_assinados: number;
  percentual: number;
  sem_contracheque: number;
  setores_pendentes: string[];
  pendentes: HoleriteAdmin[];
  pessoas_sem_contracheque: PessoaAdmin[];
  relatorio: string;
};

export type ArquivoPdf = { uri: string; nome: string; tipo: string };

function pdfs(corpo: FormData, campo: string, lista: ArquivoPdf[]) {
  lista.forEach((a) => corpo.append(campo, { uri: a.uri, name: a.nome, type: a.tipo || 'application/pdf' } as unknown as Blob));
}

export const contrachequeAdmin = {
  async painel() {
    const { data } = await api.get<PainelAdmin>(`${G}/`);
    return data;
  },
  async pessoas() {
    const { data } = await api.get<{ pessoas: { id: number; nome: string; detalhe: string | null }[] }>(`${G}/pessoas/`);
    return data.pessoas;
  },
  async holerites(f: { q?: string; ano?: number; mes?: number; assinado?: '1' | '0' }, pagina: number) {
    const { data } = await api.get<Pagina<HoleriteAdmin> & { resumo: { total: number; assinados: number; pendentes: number } }>(`${G}/holerites/`, {
      params: { ...f, q: f.q || undefined, pagina },
    });
    return data;
  },
  async importarUm(pessoa: number, mes: number, ano: number, pdf: ArquivoPdf) {
    const corpo = new FormData();
    corpo.append('pessoa', String(pessoa));
    corpo.append('mes', String(mes));
    corpo.append('ano', String(ano));
    pdfs(corpo, 'pdf', [pdf]);
    const { data } = await api.post<ResultadoImportacao>(`${G}/holerites/importar/`, corpo, MULTIPART);
    return data;
  },
  async importarLote(mes: number, ano: number, lista: ArquivoPdf[]) {
    const corpo = new FormData();
    corpo.append('mes', String(mes));
    corpo.append('ano', String(ano));
    pdfs(corpo, 'pdfs', lista);
    const { data } = await api.post<ResultadoImportacao>(`${G}/holerites/importar-lote/`, corpo, MULTIPART);
    return data;
  },
  async reimportarMes(mes: number, ano: number, pdf: ArquivoPdf) {
    const corpo = new FormData();
    corpo.append('mes', String(mes));
    corpo.append('ano', String(ano));
    pdfs(corpo, 'pdf', [pdf]);
    const { data } = await api.post<ResultadoImportacao>(`${G}/holerites/reimportar-mes/`, corpo, MULTIPART);
    return data;
  },
  async importarInformes(lista: ArquivoPdf[]) {
    const corpo = new FormData();
    pdfs(corpo, 'pdfs', lista);
    const { data } = await api.post<ResultadoImportacao>(`${G}/informes/importar/`, corpo, MULTIPART);
    return data;
  },
  async reenviarPdf(id: number, pdf: ArquivoPdf) {
    const corpo = new FormData();
    pdfs(corpo, 'pdf', [pdf]);
    const { data } = await api.post<{ mensagem: string; contracheque?: HoleriteAdmin }>(`${G}/holerites/${id}/reenviar-pdf/`, corpo, MULTIPART);
    return data;
  },
  async excluirHolerite(id: number) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/holerites/${id}/excluir/`);
    return data;
  },
  async excluirMes(mes: number, ano: number) {
    const { data } = await api.post<{ mensagem: string; excluidos: number }>(`${G}/holerites/excluir-mes/`, { mes, ano });
    return data;
  },
  async assinaturas(mes?: number, ano?: number) {
    const { data } = await api.get<Assinaturas>(`${G}/assinaturas/`, { params: { mes, ano } });
    return data;
  },
  async informes(f: { q?: string; ano?: number }, pagina: number) {
    const { data } = await api.get<Pagina<InformeAdmin>>(`${G}/informes/`, { params: { ...f, q: f.q || undefined, pagina } });
    return data;
  },
  async excluirInforme(id: number) {
    const { data } = await api.post<{ mensagem: string }>(`${G}/informes/${id}/excluir/`);
    return data;
  },
  async excluirInformesDoAno(ano: number) {
    const { data } = await api.post<{ mensagem: string; excluidos: number }>(`${G}/informes/excluir-ano/`, { ano });
    return data;
  },
};
