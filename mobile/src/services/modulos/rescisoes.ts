/**
 * Módulo Rescisões: o /rescisoes/ do portal (dados sensíveis do Departamento Pessoal). API em
 * api_mobile/modulos/rescisoes.py, que confere o papel da pessoa em cada chamada e em cada documento.
 */
import { api } from '../api';
import { anexarArquivo, type ArquivoLocal, type Feito, type Opcao } from './orcamentos_compras';

const BASE = '/m/rescisoes';
const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000 };

export type Situacao = 'vencido' | 'vencendo' | 'ok';
export type Prazo = { chave: string; rotulo: string; data: string; cumprido: boolean; situacao: string; falta: number; texto: string; base_legal: string };
export type AcessoRescisoes = { papel: string; superadmin: boolean; dp: boolean; gestor: boolean; contas_pagar: boolean; ve_salario: boolean; pode_configurar: boolean };
export type Cartao = {
  id: number;
  nome: string;
  filial: string;
  motivo: string;
  desligamento: string | null;
  valor: number | null;
  status: string;
  status_nome: string;
  aberta: boolean;
  pior: Situacao;
  etapa: Prazo | null;
  pagamento: Prazo;
  esocial: Prazo;
  travando_com: string;
  travando: string[];
};
type Filial = { id: number; nome: string };

export type Painel = {
  modo: 'kanban' | 'lista';
  acesso: AcessoRescisoes;
  dias_alerta: number;
  resumo: { abertas: number; vencidas: number; vencendo: number; a_pagar: number };
  a_caminho: { n: number; total: number; proximo: string } | null;
  etapas: { chave: string; rotulo: string; itens: Cartao[] }[];
  rescisoes: Cartao[];
  filiais: Filial[];
  status: Opcao[];
  desligamentos_acess: { id: number; nome: string; saida: string | null; loja: string | null }[];
};
export type FiltrosPainel = { modo: 'kanban' | 'lista'; q: string; filial: number | null; situacao: string; status: string };

/** Os campos do formulário da web, todos como texto (datas em ISO). */
export const CAMPOS = [
  'colaborador', 'filial', 'cnpj_filial', 'cpf', 'cargo', 'admissao', 'salario', 'empresa', 'motivo', 'tipo_aviso', 'data_aviso',
  'data_desligamento', 'valor_liquido', 'forma_pagamento', 'dados_pagamento', 'observacao', 'pedido_acess',
] as const;
export type Campos = Record<(typeof CAMPOS)[number], string>;
export type Formulario = {
  motivos: Opcao[];
  avisos: Opcao[];
  formas: Opcao[];
  filiais: Filial[];
  tipos_documento: Opcao[];
  exigidos_envio: string[];
  extensoes: string[];
  max_mb: number;
  inicial: Partial<Campos> & { colaborador_nome?: string };
  devolucao: string;
  nome: string;
};
export type Colaborador = {
  id: number;
  nome: string;
  cpf: string;
  cargo: string;
  admissao: string;
  salario: string;
  filial: number | string | null;
  filial_nome: string;
  cnpj_filial: string;
  empresa: string;
  pix: string;
  ativo: boolean;
};
export type Previa = { pagamento: string; esocial: string; envio: string; dias_aviso: number };

export type Rescisao = {
  id: number;
  nome: string;
  filial: string;
  motivo_nome: string;
  aviso_nome: string;
  desligamento: string | null;
  status: string;
  status_nome: string;
  aberta: boolean;
  devolucao: string;
  dados: {
    cpf: string;
    cargo: string;
    admissao: string | null;
    cnpj_filial: string;
    empresa: string;
    data_aviso: string | null;
    valor_liquido: number | null;
    forma: string;
    dados_pagamento: string;
    pago_em: string | null;
    valor_pago: number | null;
    pedido_acess: number | null;
    observacao: string;
    /** Só vem para quem pode ver salário (o Contas a Pagar não). */
    salario?: number | null;
  };
  travando_com: string;
  travando: string[];
  prazos: (Prazo & { da_etapa: boolean })[];
  multa_477: boolean;
  prazo_pagamento: string;
  aviso: { dias: number; anos_casa: number; projecao: string | null };
  regras: { antecipar_dia_util: boolean; dias_envio_dp: number; antecedencia_contas_pagar: number };
  exigidos: { envio: { rotulo: string; ok: boolean }[]; encerramento: { rotulo: string; ok: boolean }[] };
  documentos: { id: number; tipo: string; tipo_nome: string; nome: string; por: string | null; em: string | null; tamanho: number | null; pode_tirar: boolean; url: string }[];
  tipos_documento: Opcao[];
  aprovacoes: { necessarias: number; feitas: { por: string; em: string }[] };
  eventos: { id: number; acao: string; acao_nome: string; por: string | null; em: string; texto: string; para: string | null }[];
  pode: Record<'editar' | 'anexar' | 'remover_doc' | 'enviar' | 'aprovar' | 'devolver' | 'pagar' | 'encerrar' | 'cancelar' | 'reabrir', boolean>;
  acesso: AcessoRescisoes;
  hoje: string;
};

export type AcaoRescisao =
  | { acao: 'enviar' | 'aprovar' | 'encerrar' }
  | { acao: 'devolver' | 'cancelar' | 'reabrir'; motivo: string }
  | { acao: 'comentar'; texto: string }
  | { acao: 'remover_doc'; documento: number }
  | { acao: 'anexar'; tipo: string; arquivo: ArquivoLocal }
  | { acao: 'pagar'; pago_em: string; valor_pago: string; comprovante: ArquivoLocal };

export type PrazosConfig = { dias_envio_dp: number; antecedencia_contas_pagar: number; dias_alerta: number; aprovacoes_necessarias: number; antecipar_dia_util: boolean };
export type Configuracoes = {
  prazos: PrazosConfig;
  docs_envio: string[];
  docs_encerramento: string[];
  tipos_documento: Opcao[];
  legais: { pagamento: number; esocial: number };
  papeis: Opcao[];
  filiais: Filial[];
  acessos: { id: number; pessoa: { id: number; nome: string }; papel: string; papel_nome: string; lojas: Filial[] }[];
  pessoas: { id: number; nome: string; setor: string | null }[];
};
export type Configurar =
  | ({ o_que: 'prazos'; docs_envio: string[]; docs_encerramento: string[] } & PrazosConfig)
  | { o_que: 'acesso'; user: number; papel: string; lojas: number[] }
  | { o_que: 'remover'; acesso: number };

function emFormulario(corpo: object) {
  const f = new FormData();
  for (const [campo, valor] of Object.entries(corpo)) {
    if (valor && typeof valor === 'object') anexarArquivo(f, campo, valor as ArquivoLocal);
    else f.append(campo, String(valor ?? ''));
  }
  return f;
}

export const rescisoes = {
  async painel(f: FiltrosPainel) {
    const { data } = await api.get<Painel>(`${BASE}/`, { params: f });
    return data;
  },
  async formulario(id: number, pedido: string) {
    const { data } = await api.get<Formulario>(id ? `${BASE}/${id}/editar/` : `${BASE}/nova/`, { params: pedido ? { pedido } : {} });
    return data;
  },
  async colaboradores(q: string) {
    const { data } = await api.get<{ resultados: Colaborador[] }>(`${BASE}/colaboradores/`, { params: { q } });
    return data.resultados;
  },
  async previa(p: Pick<Campos, 'data_desligamento' | 'motivo' | 'tipo_aviso' | 'admissao' | 'data_aviso'>) {
    const { data } = await api.get<{ previa: Previa | null }>(`${BASE}/previa/`, { params: p });
    return data.previa;
  },
  /** Sem `id`, lança (com os documentos por tipo); com `id`, edita. */
  async salvar(id: number, campos: Campos, documentos: Record<string, ArquivoLocal>) {
    if (id) {
      const { data } = await api.post<Feito & { id: number }>(`${BASE}/${id}/editar/`, campos);
      return data;
    }
    const docs = Object.fromEntries(Object.entries(documentos).map(([tipo, a]) => [`doc_${tipo}`, a]));
    const { data } = await api.post<Feito & { id: number }>(`${BASE}/nova/`, emFormulario({ ...campos, ...docs }), MULTIPART);
    return data;
  },
  async rescisao(id: number) {
    const { data } = await api.get<Rescisao>(`${BASE}/${id}/`);
    return data;
  },
  /** `rescisao` volta nula quando a pessoa deixa de vê-la (Contas a Pagar devolveu ao DP). */
  async agir(id: number, a: AcaoRescisao) {
    const url = `${BASE}/${id}/acao/`;
    const comArquivo = a.acao === 'anexar' || a.acao === 'pagar';
    const { data } = comArquivo ? await api.post<Feito & { rescisao: Rescisao | null }>(url, emFormulario(a), MULTIPART) : await api.post<Feito & { rescisao: Rescisao | null }>(url, a);
    return data;
  },
  async configuracoes() {
    const { data } = await api.get<Configuracoes>(`${BASE}/configuracoes/`);
    return data;
  },
  async configurar(corpo: Configurar) {
    const { data } = await api.post<Feito>(`${BASE}/configuracoes/`, corpo);
    return data;
  },
};
