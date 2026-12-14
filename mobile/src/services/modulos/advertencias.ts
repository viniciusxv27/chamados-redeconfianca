/**
 * Módulo Advertências (/advertencias/ da web): SUPERADMIN e os gestores que ele escolher.
 * Lista com filtros e Excel, detalhe com reincidência e histórico, nova/editar, anexos, cancelar/reativar,
 * gestores (só o SUPERADMIN) e importar a planilha modelo (prévia → só o marcado).
 */
import { api } from '../api';

const BASE = '/m/advertencias';

export type StatusAdvertencia = 'SOLICITADA' | 'DOCUMENTO_ENVIADO' | 'ASSINADA' | 'CANCELADA';
export type OpcaoAdv = { valor: string; rotulo: string };
export type PessoaAdv = { id: number; nome: string; foto: string | null; setor: string | null };
export type ItemEscolha = { id: number; nome: string; detalhe?: string | null };

export type AdvertenciaResumo = {
  id: number;
  nome: string;
  colaborador_id: number | null;
  loja: string | null;
  filial: string | null;
  motivo: string;
  motivo_texto: string;
  tipo: string;
  tipo_nome: string;
  status: StatusAdvertencia;
  status_nome: string;
  data_ocorrencia: string | null;
  data_prevista: string | null;
  solicitada_em: string;
  origem: string;
  origem_nome: string;
  chamado: number | null;
  numero: number;
  reincidente: boolean;
  mesmo_motivo: boolean;
  tem_documento: boolean;
  tem_assinado: boolean;
};

export type Opcoes = { motivos: OpcaoAdv[]; status: OpcaoAdv[]; tipos: OpcaoAdv[] };

export type FiltrosAdv = { q: string; status: string; motivo: string; de: string; ate: string; loja: string; reincidente: string };

export type ListaAdvertencias = Opcoes & {
  novos_do_chamado: number;
  resumo: { total: number; solicitadas: number; enviadas: number; assinadas: number; canceladas: number; reincidentes: number };
  lojas: string[];
  filtros: FiltrosAdv;
  resultados: AdvertenciaResumo[];
  total_filtrado: number;
  limitado: boolean;
  excel: string;
  pode_gestores: boolean;
  pode_importar: boolean;
};

export type ArquivoAdv = { nome: string; url: string };
export type EventoAdv = {
  id: number;
  acao: string;
  acao_nome: string;
  autor: string | null;
  texto: string | null;
  alteracoes: { campo: string; antes: string; depois: string }[];
  em: string;
};

export type AdvertenciaDetalhe = AdvertenciaResumo & {
  colaborador: PessoaAdv | null;
  colaborador_nome: string | null;
  loja_informada: string | null;
  motivo_outro: string | null;
  relato: string | null;
  verbal_anterior: boolean;
  verbal_data: string | null;
  verbal_obs: string | null;
  observacao: string | null;
  solicitante: string | null;
  chamado_titulo: string | null;
  documento: ArquivoAdv | null;
  assinado: ArquivoAdv | null;
  cancelada_por: string | null;
  cancelada_em: string | null;
  motivo_cancelamento: string | null;
  anteriores: number;
  historico_colaborador: AdvertenciaResumo[];
  eventos: EventoAdv[];
  pode_editar: boolean;
  pode_anexar: boolean;
  pode_cancelar: boolean;
  pode_reativar: boolean;
  e_superadmin: boolean;
  /** "Excluir de vez" (só o SUPERADMIN, com motivo): some com o histórico e os arquivos. */
  pode_excluir?: boolean;
  url_web: string;
};

export type FormularioAdv = Opcoes & { colaboradores: ItemEscolha[]; hoje: string };

/** Os campos do formulário da web (adv_*), status, observação e "abrir chamado para o DP". */
export type CamposAdv = {
  adv_colaborador: number | null;
  adv_motivo: string;
  adv_motivo_outro: string;
  adv_relato: string;
  adv_data_ocorrencia: string;
  adv_data_prevista: string;
  adv_verbal_anterior: boolean;
  adv_verbal_data: string;
  adv_verbal_obs: string;
  status: string;
  observacao: string;
  abrir_chamado?: boolean;
};

export type ArquivoEscolhido = { uri: string; name: string; mimeType?: string | null };

export type RespostaAdv = { ok: boolean; mensagem: string; advertencia: AdvertenciaDetalhe };

export type Gestores = {
  gestores: { id: number; pessoa: PessoaAdv; observacao: string | null; liberado_por: string | null; criado_em: string }[];
  candidatos: ItemEscolha[];
};

export type LinhaPlanilha = {
  linha: number;
  colaborador_id: number | null;
  colaborador_nome: string;
  cadastro_nome: string;
  gestor_id: number | null;
  gestor_nome: string;
  loja: string;
  quando: string;
  quando_br: string;
  motivo: string;
  motivo_outro: string;
  motivo_texto: string;
  tipo: string;
  tipo_nome: string;
  status: string;
  status_nome: string;
  observacoes: string;
  erro: string;
  repetida: boolean;
  marcada: boolean;
};

export type PreviaPlanilha = {
  token: string;
  resumo: { total: number; novas: number; repetidas: number; erros: number; sem_cadastro: number };
  linhas: LinhaPlanilha[];
  aviso: string | null;
};

function anexo(corpo: FormData, campo: string, a: ArquivoEscolhido) {
  // React Native aceita {uri, name, type} no FormData.
  corpo.append(campo, { uri: a.uri, name: a.name, type: a.mimeType || 'application/octet-stream' } as unknown as Blob);
}

function corpoDoFormulario(c: CamposAdv) {
  return {
    ...c,
    adv_colaborador: c.adv_colaborador ? String(c.adv_colaborador) : '',
    adv_verbal_anterior: c.adv_verbal_anterior ? '1' : '',
    abrir_chamado: c.abrir_chamado ? '1' : '',
  };
}

export const advertencias = {
  async lista(f: FiltrosAdv) {
    const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v));
    const { data } = await api.get<ListaAdvertencias>(`${BASE}/`, { params, timeout: 60000 });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<AdvertenciaDetalhe>(`${BASE}/${id}/`);
    return data;
  },
  async formulario(incluir?: number | null) {
    const { data } = await api.get<FormularioAdv>(`${BASE}/formulario/`, { params: incluir ? { incluir } : undefined });
    return data;
  },
  async nova(campos: CamposAdv, arquivos: { documento?: ArquivoEscolhido | null; assinado?: ArquivoEscolhido | null }) {
    const valores = corpoDoFormulario(campos);
    if (arquivos.documento || arquivos.assinado) {
      const corpo = new FormData();
      for (const [k, v] of Object.entries(valores)) corpo.append(k, String(v ?? ''));
      if (arquivos.documento) anexo(corpo, 'documento', arquivos.documento);
      if (arquivos.assinado) anexo(corpo, 'assinado', arquivos.assinado);
      const { data } = await api.post<RespostaAdv>(`${BASE}/nova/`, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
      return data;
    }
    const { data } = await api.post<RespostaAdv>(`${BASE}/nova/`, valores);
    return data;
  },
  async editar(id: number, campos: CamposAdv) {
    const { data } = await api.post<RespostaAdv>(`${BASE}/${id}/editar/`, corpoDoFormulario(campos));
    return data;
  },
  async anexar(id: number, tipo: 'documento' | 'assinado', arquivo: ArquivoEscolhido) {
    const corpo = new FormData();
    corpo.append('tipo', tipo);
    anexo(corpo, 'arquivo', arquivo);
    const { data } = await api.post<RespostaAdv>(`${BASE}/${id}/anexar/`, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
    return data;
  },
  async cancelar(id: number, motivo: string) {
    const { data } = await api.post<RespostaAdv>(`${BASE}/${id}/cancelar/`, { motivo });
    return data;
  },
  async reativar(id: number, motivo: string) {
    const { data } = await api.post<RespostaAdv>(`${BASE}/${id}/reativar/`, { motivo });
    return data;
  },
  async excluir(id: number, motivo: string) {
    const { data } = await api.post<{ ok: boolean; mensagem: string }>(`${BASE}/${id}/excluir/`, { motivo });
    return data;
  },
  async gestores() {
    const { data } = await api.get<Gestores>(`${BASE}/gestores/`);
    return data;
  },
  async liberarGestor(user: number, observacao: string) {
    const { data } = await api.post<Gestores & { mensagem: string }>(`${BASE}/gestores/`, { user, observacao });
    return data;
  },
  async removerGestor(id: number) {
    const { data } = await api.post<Gestores & { mensagem: string }>(`${BASE}/gestores/${id}/remover/`);
    return data;
  },
  async lerPlanilha(arquivo: ArquivoEscolhido) {
    const corpo = new FormData();
    anexo(corpo, 'arquivo', arquivo);
    const { data } = await api.post<PreviaPlanilha>(`${BASE}/importar/`, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
    return data;
  },
  async aplicarPlanilha(token: string, linhas: number[]) {
    const { data } = await api.post<{ ok: boolean; criadas: number; mensagem: string }>(`${BASE}/importar/aplicar/`, { token, linhas }, { timeout: 120000 });
    return data;
  },
};
